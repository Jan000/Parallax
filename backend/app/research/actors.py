"""Akteursprofile: Wer hat wann was gesagt – und wie oft berichten welche Bubbles über die Person/Organisation?

Aus den eigenen Artikeln:
- Erwähnungen (Entität oder Phrase im Volltextindex), Verlauf je Tag, Anteil je Bubble (ohne KI).
- Aussagen: Textstellen mit dem Namen werden gesammelt; Haiku bestimmt die der Person selbst zugeschriebenen
  Aussagen (direkte und indirekte Rede) mit wörtlicher Fundstelle, die der Server im Artikel gegenprüft.
  Gebucht unter dem Budget der Belegprüfung, Ergebnis 6 Stunden zwischengespeichert (actor_profiles).
- Storys, in denen der Akteur eine Hauptrolle spielt; häufig gemeinsam genannte Akteure.
Optional ergänzt um abgeordnetenwatch-Profil und Wikipedia-Kurzinfo.
"""
from __future__ import annotations

import asyncio
import collections
import re
from datetime import UTC, datetime, timedelta

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.db.models import Article, Bubble, Source, Story

QUOTE = r"[„\"»]([^“\"«»„]{20,400})[“\"«]"
VERBS = r"(?:sagte|sagt|erklärte|erklärt|betonte|betont|schrieb|schreibt|kritisierte|kritisiert|warnte|warnt|forderte|fordert|meinte|meint|" \
        r"kündigte|so|sprach|räumte|bekräftigte|teilte|wies|nannte|bezeichnete|stellte|ergänzte|fügte|antwortete|said|says|told|wrote)"


def _patterns(name: str) -> list[re.Pattern]:
    last = name.split()[-1]
    who = rf"(?:{re.escape(name)}|{re.escape(last)})"
    return [
        re.compile(QUOTE + rf",?\s*{VERBS}\b[^.„“\"]{{0,60}}?\b{who}\b"),  # „…“, sagte (CDU-Chef) X
        re.compile(rf"\b{who}\b[^.„“\"]{{0,80}}?\b{VERBS}\b[^„“\"]{{0,40}}?[:,]?\s*" + QUOTE),  # X sagte (am Montag): „…“
        re.compile(rf"\b{VERBS}\s+(?:[\w-]+\s+){{0,4}}?{who}\s*[:,]?\s*" + QUOTE),  # erklärte (CDU-Chef) X: „…“
        re.compile(QUOTE + rf",?\s*(?:so|meint|findet)\s+{who}\b"),
    ]


def extract_quotes(name: str, text: str) -> list[str]:
    out = []
    for p in _patterns(name):
        for m in p.finditer(text or ""):
            q = m.group(1).strip()
            if q not in out:
                out.append(q)
    return out


QUOTE_CHARS = "„“”\"»«‚‘’"
REPORTED = re.compile(r"\b(habe|hätte|sei|wäre|werde|würde|wolle|könne|müsse|solle|dürfe)\b", re.I)


def _inside_quote(before: str) -> bool:
    """Steht das Ende von „before“ innerhalb eines offenen Zitats?"""
    if before.count('"') % 2:
        return True
    if before.rfind("„") > before.rfind("“") or before.rfind("»") > before.rfind("«"):
        return True
    return before.rfind("‚") > before.rfind("‘")


def _kind(kind: str, text: str, passage: str) -> str:
    """„direkt“ nur, wenn die Stelle wirklich in Anführungszeichen steht – das Modell hält indirekte Rede
    („habe angekündigt …“) sonst gelegentlich für ein Zitat."""
    if kind != "direkt" or any(c in text for c in QUOTE_CHARS):
        return kind
    pos = passage.lower().find(text.strip().lower()[:40])
    if pos >= 0:
        return "direkt" if _inside_quote(passage[:pos]) else "indirekt"
    return "indirekt" if REPORTED.search(text) else kind


class Statement(BaseModel):
    passage: str = Field(description="ID der Textstelle, z. B. P4")
    kind: Literal["direkt", "indirekt"]
    text: str = Field(description="Wörtlich aus der Textstelle kopiert: das Zitat bzw. der Satz mit der indirekten Rede (max. 300 Zeichen)")
    topic: str = Field(description="Thema in 2–5 Wörtern")


class Statements(BaseModel):
    statements: list[Statement]


STATEMENT_PROMPT = """Du erhältst Textstellen (P1, P2, …) aus Nachrichtenartikeln, in denen ein bestimmter Akteur vorkommt. Liste nur Aussagen, die diesem Akteur selbst zugeschrieben werden:
- direkt: wörtliche Rede des Akteurs (Zitat in Anführungszeichen, auch Posts/Interviews).
- indirekt: Wiedergabe seiner Äußerung oder Position („X kündigte an, …“, „X forderte …“, „laut X …“).
NICHT: Aussagen anderer über den Akteur, Beschreibungen durch Journalisten, Zitate Dritter.
„text“ kopierst du Zeichen für Zeichen aus der Textstelle. Gleiche Aussage aus mehreren Quellen nur einmal. Höchstens 20, die aussagekräftigsten zuerst."""
CACHE_H = 6


def passages(name: str, rows: list, limit: int = 60) -> list[tuple[str, int, str]]:
    """(P-ID, Zeilenindex, Textstelle) – Sätze mit dem (Nach-)Namen plus Nachbarsatz."""
    last = re.escape(name.split()[-1])
    out, seen = [], set()
    for ri, r in enumerate(rows):
        text = " ".join(x for x in (r[6], r[5]) if x)
        sents = re.split(r"(?<=[.!?“\"])\s+(?=[A-ZÄÖÜ„\"])", text)
        for i, sn in enumerate(sents):
            if re.search(rf"\b{last}\b", sn):
                p = " ".join(sents[max(0, i - 1): i + 2]).strip()[:700]
                k = _norm(p)
                if k not in seen:
                    seen.add(k)
                    out.append((f"P{len(out) + 1}", ri, p))
                    if len(out) >= limit:
                        return out
    return out


def _norm(q: str) -> str:
    return re.sub(r"\W+", " ", q.lower()).strip()[:120]


async def _statements(s, name: str, rows: list, limit: int) -> list[dict]:
    from app.db.models import LlmSettings
    from app.llm.client import structured_call
    from app.verify.evidence import PURPOSE, quote_fuzzy, quote_in, spent_today

    cfg = await s.get(LlmSettings, 1)
    ps = passages(name, rows)
    if not ps or await spent_today(s) >= cfg.verify_daily_budget_eur:
        return []
    user = f"Akteur: {name}\n\n" + "\n".join(f"{pid} [{rows[ri][9]}, {(rows[ri][3] or rows[ri][4]):%d.%m.%Y}] {p}" for pid, ri, p in ps)
    res = await structured_call(s, cfg, system=STATEMENT_PROMPT, user=user, schema=Statements, purpose=PURPOSE, model=cfg.verify_model,
                                max_tokens=8000, effort="low", expected_output_tokens=1500, budget_mode="ignore")
    if res.status != "ok" or not res.parsed:
        return []
    by_pid = {pid: (ri, p) for pid, ri, p in ps}
    out = []
    for st in res.parsed.statements:
        hit = by_pid.get(st.passage.strip().upper())
        if not hit or not (quote_in(st.text, hit[1]) or quote_fuzzy(st.text, hit[1]) >= 0.9):
            continue  # nicht wörtlich in der Textstelle → verwerfen
        r = rows[hit[0]]
        out.append({"text": st.text.strip()[:300], "kind": _kind(st.kind, st.text, hit[1]), "topic": st.topic, "source": r[9], "bubble": r[10],
                    "date": (r[3] or r[4]).isoformat(timespec="minutes"), "url": r[2], "article_id": r[0]})
        if len(out) >= limit:
            break
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


async def profile(s, name: str, days: int = 30, quotes: int = 25, use_ai: bool = True) -> dict:
    from app.db.models import ActorProfile

    name = name.strip()
    key = f"{name.lower()}|{days}"
    cached = await s.get(ActorProfile, key)
    if cached and datetime.now(UTC) - cached.built_at < timedelta(hours=CACHE_H) and (cached.data.get("ai") or not use_ai):
        return cached.data
    since = datetime.now(UTC) - timedelta(days=days)
    cond = or_(Article.entities.any(name), Article.tsv.op("@@")(func.phraseto_tsquery("simple", name)))
    rows = (await s.execute(
        select(Article.id, Article.title, Article.url_canonical, Article.published_at, Article.fetched_at, Article.body_text, Article.lead,
               Article.entities, Article.story_id, Source.name, Bubble.slug, Bubble.name)
        .join(Source, Source.id == Article.source_id).join(Bubble, Bubble.id == Source.bubble_id)
        .where(cond, Article.fetched_at >= since).order_by(Article.published_at.desc().nulls_last()).limit(800)
    )).all()
    by_bubble = collections.Counter(r[11] for r in rows)
    by_day = collections.Counter(((r[3] or r[4]).date().isoformat()) for r in rows)
    co = collections.Counter(e for r in rows for e in set(r[7] or []) if e != name and e not in name and name not in e)

    found = await _statements(s, name, rows, quotes) if use_ai else []
    if not use_ai or not found:
        seen = set()
        for r in rows:  # kostenloser Rückfall: nur eindeutige wörtliche Rede
            for q in extract_quotes(name, " ".join(x for x in (r[6], r[5]) if x)):
                if _norm(q) not in seen and len(found) < quotes:
                    seen.add(_norm(q))
                    found.append({"text": q, "kind": "direkt", "source": r[9], "bubble": r[10],
                                  "date": (r[3] or r[4]).isoformat(timespec="minutes"), "url": r[2], "article_id": r[0]})

    story_ids = [sid for sid, _n in collections.Counter(r[8] for r in rows if r[8]).most_common(10)]
    stories = []
    if story_ids:
        st = {x.id: x for x in (await s.scalars(select(Story).where(Story.id.in_(story_ids)))).all()}
        stories = [{"id": i, "title": st[i].title, "last_updated": st[i].last_updated.isoformat(timespec="minutes") if st[i].last_updated else None, "sources": st[i].source_count}
                   for i in story_ids if i in st]

    data = {
        "name": name, "days": days, "mentions": len(rows), "by_bubble": dict(by_bubble.most_common()),
        "by_day": dict(sorted(by_day.items())), "statements": found, "stories": stories,
        "related": [e for e, _ in co.most_common(12)], "ai": use_ai, "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "Aussagen automatisch aus Artikeltexten zugeordnet und wörtlich gegengeprüft; im Zweifel am Original prüfen.",
    }
    if cached:
        cached.data, cached.built_at = data, datetime.now(UTC)
    else:
        s.add(ActorProfile(key=key, data=data))
    await s.commit()
    return data


async def enrich(name: str) -> dict:
    """abgeordnetenwatch-Profil (falls Politiker/in) und Wikipedia-Kurzinfo – parallel, Fehler werden ignoriert."""
    from app.research import primary

    async def aw():
        try:
            p = await primary.politician(name)
            return p if p.get("name") and p["name"].lower() == name.lower() else None
        except Exception:  # noqa: BLE001
            return None

    async def wiki():
        try:
            w = await primary.wikipedia(name, chars=700)
            return w if w.get("title") else None
        except Exception:  # noqa: BLE001
            return None

    a, w = await asyncio.gather(aw(), wiki())
    return {"politician": a, "wikipedia": w}
