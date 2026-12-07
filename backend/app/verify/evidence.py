"""Belegprüfung: Stehen die Aussagen einer Analyse wirklich in den verlinkten Quellen?

Zwei Stufen:
1. Ohne KI: Charakteristische Formulierungen („wording“ im Framing) müssen wörtlich im Artikel vorkommen.
2. Mit KI (Standard Haiku, eigenes Tagesbudget): Für jede Aussage (Fakt, Behauptung, Meinung, Zeitachse)
   prüft das Modell nur gegen die zitierten Quellen und liefert ein wörtliches Zitat als Beleg. Der Server
   kontrolliert anschließend, ob dieses Zitat tatsächlich im Quelltext steht. Ein Beleg, der nicht im Text
   gefunden wird, zählt nicht.

Ergebnis (JSONB `verification` an der Analyse):
{"checked_at", "model", "cost_eur", "summary": {verdict: n}, "items": {section: [ {verdict, quote, article_id, note} ]},
 "wording": [[bool, …] je Framing-Eintrag]}
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.db.models import Article, LlmSettings, LlmUsage, Source, StoryAnalysis, TopicAnalysis
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

PURPOSE = "verification"
SECTIONS = ("facts", "claims", "opinions", "timeline")
SOURCE_CHARS = 8000  # je Quelle – mindestens so viel, wie die Analyse sah (Story 1500, Thema bis 8000)
TOTAL_CHARS = 200_000  # Obergrenze je Prüf-Block
BATCH = 15  # Aussagen je Prüfaufruf (sonst verbraucht das Denken die Ausgabegrenze)
VERDICTS = ("belegt", "teilweise", "nicht_belegt", "widerspricht")
# Formulierungen, mit denen die Begründung ein „widerspricht“ selbst relativiert
HEDGE = re.compile(r"\b(teilweise|zwar|im kern|sinngemäß|ungenau|eingeschränkt|stimmig|entspricht|zutreffend|verkürzt|zugespitzt)\b", re.I)


# ---------------------------------------------------------------- Normalisierung / Zitatprüfung
def norm(t: str | None) -> str:
    t = unicodedata.normalize("NFKC", t or "").lower()
    t = re.sub(r"[„“”‚‘’»«\"'`´]", "", t)
    t = re.sub(r"[‐-―−-]", "-", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip(" .,;:")


def quote_in(quote: str, text: str) -> bool:
    """Steht das Zitat (normalisiert) im Text? Auslassungen „…“ teilen das Zitat in Stücke, die alle vorkommen müssen."""
    q = norm(quote)
    if len(q) < 8:
        return False
    hay = norm(text)
    parts = [p.strip() for p in re.split(r"\s*(?:\.\.\.|…|\[\.\.\.\])\s*", q) if len(p.strip()) >= 8]
    return bool(parts) and all(p in hay for p in parts)


FUZZY_MIN = 0.9


def quote_fuzzy(quote: str, text: str) -> float:
    """Beste Ähnlichkeit (0–1) des Zitats mit einer gleich langen Wortfolge im Text (fängt Beugungen/Tippfehler ab)."""
    from difflib import SequenceMatcher

    qw, hw = norm(quote).split(), norm(text).split()
    n = len(qw)
    if n < 4 or len(hw) < n:
        return 0.0
    q = " ".join(qw)
    anchors = {w for w in qw[:2] + qw[-2:] if len(w) > 3}
    best = 0.0
    for i, w in enumerate(hw):
        if w not in anchors:
            continue
        for start in (i - qw.index(w) if w in qw else i, i - (n - 1 - qw[::-1].index(w)) if w in qw else i):
            if 0 <= start <= len(hw) - n:
                r = SequenceMatcher(None, q, " ".join(hw[start:start + n])).ratio()
                if r > best:
                    best = r
                    if best >= 0.98:
                        return best
    return best


def wording_found(phrases: list[str], texts: list[str]) -> list[bool]:
    hay = " ".join(norm(t) for t in texts)
    return [bool(norm(p)) and norm(p) in hay for p in phrases]


# ---------------------------------------------------------------- KI-Schema
class Check(BaseModel):
    # Reihenfolge bewusst: erst Beleg und Abgleich, dann das Urteil – sonst legt sich das Modell fest,
    # bevor es verglichen hat (Urteil „widerspricht“ mit Begründung „teilweise stimmig“).
    id: str = Field(description="ID der Aussage, z. B. S3")
    source: str = Field("", description="Quellen-ID des Belegs, z. B. Q2; leer, wenn nichts gefunden")
    quote: str = Field("", description="Wörtlich kopierte Textstelle (max. 300 Zeichen) aus dieser Quelle; leer, wenn nichts gefunden")
    note: str = Field("", description="Kurzer Abgleich Aussage ↔ Textstelle: was stimmt, was fehlt oder abweicht (bei voller Übereinstimmung leer)")
    verdict: Literal["belegt", "teilweise", "nicht_belegt", "widerspricht"] = Field(description="Urteil – muss zum Abgleich passen")


class VerifyOut(BaseModel):
    checks: list[Check]


SYSTEM_PROMPT = """Du prüfst Belege. Du erhältst nummerierte Quelltexte (Q1, Q2, …) und Aussagen (S1, S2, …) einer Nachrichtenanalyse. Jede Aussage nennt die Quellen, auf die sie sich stützt.

Prüfe jede Aussage ausschließlich gegen ihre genannten Quellen – nicht gegen dein Wissen:
- belegt: Die Quelle sagt das im Kern so (Umformulierung erlaubt, Zahlen/Namen/Daten müssen stimmen).
- teilweise: Ein Teil stimmt, ein Teil fehlt, ist zugespitzt oder ungenau (z. B. falsche Zahl, fehlende Einschränkung).
- nicht_belegt: Steht in den genannten Quellen nicht.
- widerspricht: Die Quelle sagt ausdrücklich das Gegenteil (z. B. andere Zahl, Person bestreitet genau das, Ereignis fand nicht statt). Ungenaue, verkürzte oder zugespitzte Wiedergabe, abweichende Formulierung oder unpräzise Zuschreibung ist NICHT widerspricht, sondern teilweise.
Bei Behauptungen und Meinungen (mit „von:“) prüfst du die Zuschreibung: Berichtet die Quelle, dass genau diese Person/Institution das sagt? Ob die Behauptung inhaltlich wahr ist, spielt keine Rolle.
Bei Zeitachsen-Einträgen prüfst du Ereignis und Datum. Relative Zeitangaben der Quelle („gestern“, „am Donnerstag“, „Anfang Januar“) löst du mit ihrem Veröffentlichungsdatum auf – ein so errechnetes Datum gilt als belegt.

Zu jedem Urteil außer nicht_belegt gibst du die Quellen-ID und eine WÖRTLICH kopierte Textstelle (Zeichen für Zeichen, ohne Umformulierung, höchstens 300 Zeichen) an, die dein Urteil trägt. Kurze Auslassungen markierst du mit „…“. Erfinde nie ein Zitat; findest du keines, ist das Urteil nicht_belegt.
Urteil und Abgleich müssen zusammenpassen: Stützt die Textstelle die Aussage im Kern, ist das Urteil belegt oder teilweise.
Antworte für jede Aussage genau einmal."""


# ---------------------------------------------------------------- Aufbereitung
def statements(result: dict) -> list[tuple[str, int, dict]]:
    """(Abschnitt, Index, Eintrag) aller prüfbaren Aussagen mit Quellen."""
    out = []
    for sec in SECTIONS:
        for i, it in enumerate(result.get(sec) or []):
            if isinstance(it, dict) and it.get("article_ids") and (it.get("text") or it.get("event")):
                out.append((sec, i, it))
    return out


def _stmt_text(sec: str, it: dict) -> str:
    if sec == "timeline":
        return f"{it.get('date', '')}: {it.get('event', '')}"
    by = f" (von: {it['by']})" if it.get("by") else ""
    return f"{it.get('text', '')}{by}"


LABEL = {"facts": "Fakt", "claims": "Behauptung", "opinions": "Meinung", "timeline": "Zeitachse"}


WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")


def source_block(ids: list[int], texts: dict[int, tuple[str, str]], dates: dict[int, datetime] | None = None) -> tuple[str, dict[int, str]]:
    """Nummerierte Quelltexte (Q1, Q2 …); liefert Text und article_id → Q-ID."""
    used = sorted(a for a in set(ids) if a in texts)
    per = min(SOURCE_CHARS, max(800, TOTAL_CHARS // max(1, len(used))))
    qid = {a: f"Q{n}" for n, a in enumerate(used, 1)}
    parts = ["Quellen:"]
    for a in used:
        name, txt = texts[a]
        d = (dates or {}).get(a)
        when = f" · veröffentlicht {WEEKDAYS[d.weekday()]}, {d:%d.%m.%Y}" if d else ""
        parts.append(f"\n[{qid[a]}] {name}{when}\n{txt[:per]}")
    return "\n".join(parts), qid


def statement_block(stmts: list[tuple[str, int, dict]], qid: dict[int, str]) -> str:
    parts = ["\nAussagen:"]
    for n, (sec, _i, it) in enumerate(stmts, 1):
        refs = ", ".join(qid[a] for a in it["article_ids"] if a in qid)
        parts.append(f"S{n} [{LABEL[sec]}; Quellen: {refs or '–'}] {_stmt_text(sec, it)}")
    return "\n".join(parts)


def build_prompt(stmts: list[tuple[str, int, dict]], texts: dict[int, tuple[str, str]],
                 dates: dict[int, datetime] | None = None) -> tuple[str, dict[str, int]]:
    """texts: article_id → (Quellenname, Text); dates: Erscheinungsdatum (für „gestern“, „am Donnerstag“ …).
    Liefert Prompt und Q-ID → article_id."""
    src, qid = source_block([a for _s, _i, it in stmts for a in it["article_ids"]], texts, dates)
    return src + "\n" + statement_block(stmts, qid), {v: k for k, v in qid.items()}


async def _texts(s, ids: set[int]) -> tuple[dict[int, tuple[str, str]], dict[int, datetime]]:
    rows = (await s.execute(select(Article, Source.name).join(Source, Source.id == Article.source_id).where(Article.id.in_(ids)))).all()
    out, dates = {}, {}
    for a, name in rows:
        txt = "\n".join(x for x in (a.title, a.lead, a.body_text) if x)
        out[a.id] = (name, txt)
        if a.published_at or a.fetched_at:
            dates[a.id] = (a.published_at or a.fetched_at).astimezone()
    return out, dates


async def spent_today(s) -> Decimal:
    from app.llm.budget import period_starts

    day0, _ = period_starts()
    v = await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= day0))
    return Decimal(str(v or 0))


def summarize(items: dict[str, list[dict]], wording: list[list[bool]]) -> dict:
    summ = {v: 0 for v in (*VERDICTS, "zitat_fehlt", "ohne_quelle")}
    for lst in items.values():
        for c in lst:
            summ[c["verdict"]] = summ.get(c["verdict"], 0) + 1
    flat = [w for row in wording for w in row]
    summ["wording_found"], summ["wording_total"] = sum(flat), len(flat)
    return summ


async def verify_result(s, cfg: LlmSettings, result: dict, ref_id: int, kind: str, override_budget: bool = False) -> dict:
    """Prüft ein Analyse-Ergebnis (facts/claims/opinions/timeline/framing bzw. bubble_views).
    override_budget: Tagesbudget der Prüfung bewusst überschreiten (vom Nutzer bestätigt)."""
    stmts = statements(result)
    framing = result.get("framing") or result.get("bubble_views") or []
    ids = {a for _s, _i, it in stmts for a in it["article_ids"]} | {a for f in framing for a in (f.get("article_ids") or [])}
    texts, dates = await _texts(s, ids)

    wording = [wording_found(f.get("wording") or [], [texts[a][1] for a in (f.get("article_ids") or []) if a in texts]) for f in framing]
    items: dict[str, list[dict]] = {sec: [{"verdict": "ohne_quelle"} for _ in (result.get(sec) or [])] for sec in SECTIONS}
    out = {"checked_at": datetime.now(UTC).isoformat(timespec="seconds"), "model": None, "cost_eur": 0.0, "items": items, "wording": wording}

    if not stmts:
        out["summary"] = summarize(items, wording)
        return out
    if not override_budget and await spent_today(s) >= cfg.verify_daily_budget_eur:
        out["status"] = "budget"
        out["summary"] = summarize(items, wording)
        return out

    from app.llm.client import structured_call

    statuses = []
    chunks = [stmts[b:b + BATCH] for b in range(0, len(stmts), BATCH)]
    # Mehrere Blöcke: Quelltexte einmal als gemeinsamer, zwischengespeicherter Anfang (Prompt-Caching),
    # jeder Block schickt danach nur seine Aussagen
    shared = None
    if len(chunks) > 1:
        prefix, qid = source_block([a for _s, _i, it in stmts for a in it["article_ids"]], texts, dates)
        shared = (prefix, qid, {v: k for k, v in qid.items()})

    async def run(chunk: list, depth: int = 0) -> None:
        if shared:
            user, qmap, cache_prefix = statement_block(chunk, shared[1]), shared[2], shared[0]
        else:
            (user, qmap), cache_prefix = build_prompt(chunk, texts, dates), None
        res = await structured_call(
            s, cfg, system=SYSTEM_PROMPT, user=user, schema=VerifyOut, purpose=PURPOSE, ref_id=ref_id, model=cfg.verify_model,
            max_tokens=12000, effort="low", expected_output_tokens=90 * len(chunk) + 300, budget_mode="ignore", cache_prefix=cache_prefix,
        )
        out["model"] = res.model or out["model"]
        out["cost_eur"] += float(res.cost_eur or 0)
        if res.status == "truncated" and len(chunk) >= 4 and depth < 2:
            # Ausgabegrenze (meist durch Denken) erreicht: in zwei kleineren Blöcken erneut prüfen
            half = len(chunk) // 2
            await run(chunk[:half], depth + 1)
            await run(chunk[half:], depth + 1)
            return
        statuses.append(res.status)
        if res.status != "ok" or not res.parsed:
            out["detail"] = res.detail
            return
        _apply(chunk, res.parsed.checks, qmap, texts, items)

    for chunk in chunks:
        await run(chunk)
    out["status"] = "ok" if all(x == "ok" for x in statuses) else ("partial" if "ok" in statuses else statuses[-1])
    out["summary"] = summarize(items, wording)
    return out


def _apply(chunk, checks, qmap, texts, items) -> None:
    """Urteile übernehmen; Belege per Zitat-Gegenprobe absichern."""
    by_id = {c.id.strip().upper(): c for c in checks}
    for n, (sec, i, it) in enumerate(chunk, 1):
        c = by_id.get(f"S{n}")
        if c is None:
            items[sec][i] = {"verdict": "nicht_belegt", "note": "nicht geprüft"}
            continue
        aid = qmap.get(c.source.strip().upper())
        # interne Quellen-IDs (Q3) in der Begründung durch Quellennamen ersetzen
        note = re.sub(r"\bQ(\d+)\b", lambda m: texts.get(qmap.get(m.group(0)), (m.group(0),))[0], c.note.strip())
        verdict = c.verdict
        if verdict == "widerspricht" and HEDGE.search(note):
            verdict = "teilweise"  # Begründung schränkt selbst ein („zwar …“, „teilweise stimmig“) → kein Widerspruch
        entry = {"verdict": verdict, "note": note or None}
        if c.verdict != "nicht_belegt":
            # Gegenprobe: Zitat muss in der angegebenen (oder einer anderen zitierten) Quelle stehen
            cands = ([aid] if aid else []) + [a for a in it["article_ids"] if a != aid]
            hit = next((a for a in cands if a in texts and quote_in(c.quote, texts[a][1])), None)
            if hit is None:
                best = max(((quote_fuzzy(c.quote, texts[a][1]), a) for a in cands if a in texts), default=(0.0, None))
                if best[0] >= FUZZY_MIN:
                    hit = best[1]
                    entry["quote_similarity"] = round(best[0], 2)  # Zitat nur leicht abweichend (z. B. Beugung)
            if hit is None:
                entry = {"verdict": "zitat_fehlt", "claimed": c.verdict, "claimed_quote": c.quote.strip()[:300],
                         "note": "Das genannte Zitat steht so nicht in der Quelle."}
            else:
                entry.update(quote=c.quote.strip()[:300], article_id=hit)
        items[sec][i] = {k: v for k, v in entry.items() if v is not None}


async def verify_analysis(kind: Literal["story", "topic"], analysis_id: int, override_budget: bool = False) -> dict | None:
    """Belegprüfung einer gespeicherten Analyse ausführen und am Datensatz ablegen."""
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if kind == "story":
            a = await s.get(StoryAnalysis, analysis_id)
            if a is None:
                return None
            result = {"facts": a.facts, "claims": a.claims, "opinions": a.opinions, "framing": a.framing}
            ref = a.story_id
        else:
            a = await s.get(TopicAnalysis, analysis_id)
            if a is None or not a.result:
                return None
            result, ref = a.result, a.id
        v = await verify_result(s, cfg, result, ref, kind, override_budget)
        a.verification = v
        await s.commit()
        log.info("verification %s %s: %s", kind, analysis_id, v.get("summary"))
        return v


# ---------------------------------------------------------------- Statistik
PROBLEMS = ("teilweise", "nicht_belegt", "widerspricht", "zitat_fehlt")


def aggregate(rows: list[tuple[str, str, datetime, dict]]) -> dict:
    """Prüfergebnisse zusammenfassen: (Art, Analyse-Modell, Datum, verification) → Quoten je Modell, Abschnitt und Woche.
    Quote „belegt“ = belegt / geprüfte Aussagen (ohne Aussagen ohne Quellenangabe)."""
    def bucket() -> dict:
        return {"analyses": 0, "checked": 0, "belegt": 0, **{p: 0 for p in PROBLEMS}}

    def add(b: dict, counts: dict, analysis: bool = True) -> None:
        b["analyses"] += 1 if analysis else 0
        for k, v in counts.items():
            if k in b:
                b[k] += v
            if k in ("belegt", *PROBLEMS):
                b["checked"] += v

    total, by_model, by_kind, by_week, by_section = bucket(), {}, {}, {}, {}
    for kind, model, created, v in rows:
        items = (v or {}).get("items") or {}
        sec_counts: dict[str, dict] = {}
        for sec, its in items.items():
            c = sec_counts.setdefault(sec, {})
            for it in its:
                c[it.get("verdict")] = c.get(it.get("verdict"), 0) + 1
        counts: dict[str, int] = {}
        for c in sec_counts.values():
            for k, n in c.items():
                counts[k] = counts.get(k, 0) + n
        add(total, counts)
        add(by_model.setdefault(model, bucket()), counts)
        add(by_kind.setdefault(kind, bucket()), counts)
        wk = created.strftime("%G-W%V")
        add(by_week.setdefault(wk, bucket()), counts)
        for sec, c in sec_counts.items():
            add(by_section.setdefault(sec, bucket()), c, analysis=False)

    def fin(b: dict) -> dict:
        return {**b, "rate": round(b["belegt"] / b["checked"], 3) if b["checked"] else None}

    return {
        **fin(total),
        "by_model": [{"model": m, **fin(b)} for m, b in sorted(by_model.items(), key=lambda x: -x[1]["analyses"])],
        "by_kind": {k: fin(b) for k, b in by_kind.items()},
        "by_section": {k: fin(b) for k, b in by_section.items()},
        "by_week": [{"week": w, **fin(b)} for w, b in sorted(by_week.items())],
    }


async def stats(s, days: int = 90) -> dict:
    from datetime import UTC, timedelta

    from sqlalchemy import select

    from app.db.models import StoryAnalysis, TopicAnalysis

    since = datetime.now(UTC) - timedelta(days=days)
    rows: list = []
    for kind, m in (("story", StoryAnalysis), ("topic", TopicAnalysis)):
        res = await s.execute(select(m.model, m.created_at, m.verification).where(m.created_at >= since, m.verification.is_not(None)))
        rows += [(kind, mo, c, v) for mo, c, v in res.all() if (v or {}).get("status") == "ok"]
    # Behauptungsprüfungen im Recherche-Assistenten (app/verify/claims.py); Modell = Modell des Gesprächs
    from app.db.models import ChatMessage, ChatSession

    res = await s.execute(
        select(ChatSession.model, ChatMessage.created_at, ChatMessage.verification)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(ChatMessage.created_at >= since, ChatMessage.verification.is_not(None))
    )
    rows += [("claim", mo, c, v) for mo, c, v in res.all() if (v or {}).get("status") == "ok"]
    return {"days": days, **aggregate(rows)}
