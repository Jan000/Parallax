"""Creator-Modus: aus belegtem Material ein kurzes Sprechskript, Faktenkarten und einen Quellenblock erzeugen.

Material:
- story: neueste Analyse (Fakten mit Ergebnis der Belegprüfung, Behauptungen mit Urheber, Meinungen, Framing, Kontext),
- topic: Themen-Analyse (Überblick, Fakten, Behauptungen, Zeitachse, Sicht der Bubbles),
- chat: letzte Antwort des Recherche-Assistenten (z. B. eine Behauptungsprüfung) mit ihren Links,
- project: Notizen und das Material der enthaltenen Storys/Themen-Analysen.
Quellen werden im Prompt als S1, S2 … geführt; Links kommen aus der Datenbank bzw. dem Gesprächstext, nie vom Modell.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Article, Bubble, ChatMessage, ProjectItem, Source, StoryAnalysis, TopicAnalysis

PURPOSE = "creator"
MAX_TOKENS = 12000
DEFAULT_OUTPUT = 2500
WORDS_PER_SECOND = 2.4


class Segment(BaseModel):
    text: str = Field(description="Gesprochener Satz/Abschnitt")
    refs: list[str] = Field(default_factory=list, description="Quellen-IDs (S1 …) für die Aussage; leer bei Überleitungen")


class Card(BaseModel):
    text: str = Field(description="Eine Aussage für eine Bildkarte, max. 140 Zeichen")
    status: Literal["belegt", "umstritten", "unklar", "meinung"]
    by: str = Field("", description="Bei umstritten/meinung: wer das sagt")
    refs: list[str] = Field(default_factory=list)


class Issue(BaseModel):
    quote: str = Field(description="Wörtliche Stelle aus dem Skript des Nutzers")
    problem: str = Field(description="Was daran nicht neutral oder nicht belegt ist")
    suggestion: str = Field(description="Neutralerer, belegter Formulierungsvorschlag")


class CreatorOut(BaseModel):
    title: str = Field(description="Arbeitstitel des Videos, sachlich, max. 70 Zeichen")
    hook: str = Field(description="Einstiegssatz, der neugierig macht, ohne zu übertreiben")
    segments: list[Segment]
    outro: str = Field(description="Schluss: Einordnung, was offen ist, Hinweis auf Quellen in der Beschreibung")
    cards: list[Card] = Field(description="3–6 Faktenkarten")
    caveat: str = Field(description="Was unklar/umstritten ist und im Video nicht als Tatsache dargestellt werden darf")
    hashtags: list[str] = Field(description="Bis zu 5 sachliche Hashtags ohne #-Zeichen")
    neutrality: list[Issue] = Field(default_factory=list, description="Nur wenn ein eigenes Skript geprüft werden soll")


SYSTEM_PROMPT = """Du hilfst Creatorinnen und Creatorn, die in kurzen Videos (TikTok, Reels, Shorts) sachlich über Politik und Nachrichten aufklären.

Regeln:
- Verwende nur das gelieferte Material. Als Tatsache darfst du nur darstellen, was dort als belegt markiert ist. Behauptungen und Meinungen nur mit Urheber („laut …“, „X sagt …“).
- Neutral: keine Wertung von Parteien, Personen oder Medien; unterschiedliche Sichtweisen fair nebeneinander. Keine Zuspitzung, kein Clickbait, keine Angst- oder Empörungssprache – trotzdem verständlich und lebendig.
- Verständlich ohne Vorwissen: kurze Sätze, Fachbegriffe kurz erklären, Zahlen gerundet und mit Bezug.
- Länge: Das gesprochene Skript (hook + segments + outro) hat höchstens {words} Wörter (≈ {seconds} Sekunden).
- Jede Sachaussage in segments bekommt ihre Quellen-IDs (S1 …). Erfinde keine IDs und keine Links.
- Tonfall: {tone}.
- Faktenkarten: je eine prägnante Aussage; Status ehrlich (belegt / umstritten / unklar / meinung).
- Schreibe auf Deutsch."""

NEUTRALITY_PROMPT = """
Zusätzlich: Prüfe das folgende eigene Skript des Nutzers auf Neutralität und Belegbarkeit anhand des Materials. Liste in „neutrality“ jede Stelle, die wertet, zuspitzt, Meinung als Tatsache darstellt, eine Gegenposition weglässt oder nicht vom Material gedeckt ist – mit konkretem Verbesserungsvorschlag. Ist alles in Ordnung, bleibt die Liste leer.

Skript des Nutzers:
"""


class Material:
    def __init__(self) -> None:
        self.title = ""
        self.lines: list[str] = []
        self.sources: dict[str, dict] = {}  # S-ID → {name, title, url, date}
        self._by_key: dict[str, str] = {}

    def src(self, key: str, name: str, title: str | None, url: str | None, date: datetime | None) -> str:
        if key in self._by_key:
            return self._by_key[key]
        sid = f"S{len(self.sources) + 1}"
        self._by_key[key] = sid
        self.sources[sid] = {"name": name, "title": title, "url": url, "date": date.date().isoformat() if date else None}
        return sid


async def _article_sources(s, m: Material, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = (await s.execute(select(Article, Source.name).join(Source, Source.id == Article.source_id).where(Article.id.in_(ids)))).all()
    return {a.id: m.src(f"a{a.id}", name, a.title, a.url_canonical, a.published_at or a.fetched_at) for a, name in rows}


def _refs(it: dict, amap: dict[int, str]) -> str:
    ids = [amap[a] for a in (it.get("article_ids") or []) if a in amap]
    return f" [{', '.join(dict.fromkeys(ids))}]" if ids else ""


async def _story(s, m: Material, story_id: int) -> None:
    an = await s.scalar(select(StoryAnalysis).where(StoryAnalysis.story_id == story_id).order_by(StoryAnalysis.version.desc()).limit(1))
    if an is None:
        raise ValueError("Für diese Story gibt es noch keine Analyse.")
    m.title = m.title or an.neutral_headline
    ids = {a for sec in (an.facts, an.claims, an.opinions, an.framing) for it in (sec or []) for a in (it.get("article_ids") or [])}
    amap = await _article_sources(s, m, sorted(ids))
    checks = (an.verification or {}).get("items", {})
    m.lines.append(f"## Story: {an.neutral_headline}\n{an.summary or ''}")
    fact_checks = checks.get("facts") or []
    for i, f in enumerate(an.facts or []):
        v = fact_checks[i].get("verdict") if i < len(fact_checks) else None
        status = "belegt" if v in (None, "belegt") else ("teilweise belegt – vorsichtig formulieren" if v == "teilweise" else "NICHT belegt – nicht verwenden")
        m.lines.append(f"- Fakt ({status}): {f.get('text')}{_refs(f, amap)}")
    for c in an.claims or []:
        m.lines.append(f"- Behauptung von {c.get('by')}: {c.get('text')}{_refs(c, amap)}")
    for o in an.opinions or []:
        m.lines.append(f"- Meinung von {o.get('by')}: {o.get('text')}{_refs(o, amap)}")
    bubbles = {b.slug: b.name for b in (await s.scalars(select(Bubble))).all()}
    for fr in an.framing or []:
        m.lines.append(f"- Darstellung {bubbles.get(fr.get('bubble'), fr.get('bubble'))}: {fr.get('emphasis')} (Ton: {fr.get('tone')}){_refs(fr, amap)}")
    if an.missing_context:
        m.lines.append(f"- Fehlender Kontext: {an.missing_context}")


async def _topic(s, m: Material, topic_id: int) -> None:
    t = await s.get(TopicAnalysis, topic_id)
    if t is None or not t.result:
        raise ValueError("Themen-Analyse nicht gefunden oder nicht fertig.")
    r = t.result
    m.title = m.title or r.get("title") or t.query
    amap = await _article_sources(s, m, list(t.article_ids or []))
    m.lines.append(f"## Thema: {r.get('title') or t.query}\n{r.get('overview') or ''}\nAktueller Stand: {r.get('current_state') or ''}")
    for f in r.get("facts") or []:
        m.lines.append(f"- Fakt (belegt): {f.get('text')}{_refs(f, amap)}")
    for c in r.get("claims") or []:
        m.lines.append(f"- Behauptung von {c.get('by')}: {c.get('text')}{_refs(c, amap)}")
    for e in (r.get("timeline") or [])[:12]:
        m.lines.append(f"- {e.get('date')}: {e.get('event')}{_refs(e, amap)}")
    for v in r.get("bubble_views") or []:
        m.lines.append(f"- Sicht {v.get('bubble')}: {v.get('summary')}{_refs(v, amap)}")


async def _chat(s, m: Material, session_id: int) -> None:
    msgs = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.role == "assistant").order_by(ChatMessage.id))).all()
    from app.api.chat import assistant_text

    text = "\n\n".join(t for msg in msgs if (t := assistant_text(msg.content or []))).strip()
    if not text:
        raise ValueError("Das Gespräch enthält noch keine Antwort.")

    def link(mt: re.Match) -> str:
        url = mt.group(2)
        if url.startswith("parallax://"):
            return mt.group(1)
        sid = m.src(url, re.sub(r"^www\.", "", url.split("/")[2]) if "//" in url else url, mt.group(1), url, None)
        return f"{mt.group(1)} [{sid}]"

    m.title = m.title or "Recherche"
    m.lines.append("## Recherche-Ergebnis (Belege als [S…])\n" + re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text[-12000:]))


async def collect(s, kind: str, ref_id: int) -> Material:
    m = Material()
    if kind == "story":
        await _story(s, m, ref_id)
    elif kind == "topic":
        await _topic(s, m, ref_id)
    elif kind == "chat":
        await _chat(s, m, ref_id)
    elif kind == "project":
        from app.db.models import Project

        p = await s.get(Project, ref_id)
        if p is None:
            raise ValueError("Projekt nicht gefunden")
        m.title = p.name
        items = (await s.scalars(select(ProjectItem).where(ProjectItem.project_id == ref_id).order_by(ProjectItem.created_at))).all()
        notes = [f"- Notiz: {x.note}" for x in items if x.note]
        if notes:
            m.lines.append("## Notizen des Nutzers (nicht automatisch belegt)\n" + "\n".join(notes))
        for x in items[:8]:
            try:
                if x.kind == "story":
                    await _story(s, m, x.ref_id)
                elif x.kind == "topic":
                    await _topic(s, m, x.ref_id)
                elif x.kind == "chat":
                    await _chat(s, m, x.ref_id)
            except ValueError:
                continue
    if not m.lines:
        raise ValueError("Kein verwertbares Material gefunden.")
    return m


def prompts(m: Material, seconds: int, tone: str, own_script: str | None) -> tuple[str, str]:
    words = int(seconds * WORDS_PER_SECOND)
    tone_txt = {"sachlich": "sachlich und ruhig", "locker": "locker und direkt (duzen), aber seriös", "jung": "jugendgerecht, einfach, duzen, ohne Anbiederung"}.get(tone, tone)
    system = SYSTEM_PROMPT.format(words=words, seconds=seconds, tone=tone_txt)
    srcs = "\n".join(f"{sid}: {v['name']} – {v.get('title') or ''} ({v.get('date') or 'o. D.'})" for sid, v in m.sources.items())
    user = "Material:\n" + "\n".join(m.lines) + "\n\nQuellen:\n" + srcs
    if own_script:
        user += "\n" + NEUTRALITY_PROMPT + own_script.strip()[:6000]
    return system, user


TRACKING = re.compile(r"^(utm_\w+|maca|ref|fbclid|gclid|wt_\w+|at_\w+|xtor)$", re.I)


def clean_url(url: str | None) -> str | None:
    """Tracking-Parameter entfernen (Links in Videobeschreibungen sollen sauber sein)."""
    if not url or "?" not in url:
        return url
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    u = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), u.fragment))


def _de(iso: str | None) -> str | None:
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}" if iso and len(iso) >= 10 else None


def description(out: dict, sources: dict[str, dict]) -> str:
    """Text für die Videobeschreibung: Kurzfassung + Quellenliste (nur tatsächlich verwendete Quellen)."""
    used = []
    for seg in out.get("segments", []):
        used += seg.get("refs", [])
    for c in out.get("cards", []):
        used += c.get("refs", [])
    used = [u for u in dict.fromkeys(used) if u in sources]
    lines = [out.get("hook", ""), "", "Quellen:"]
    for u in used:
        v = sources[u]
        url = clean_url(v.get("url"))
        lines.append(f"• {v['name']}: {v.get('title') or ''}" + (f" ({_de(v.get('date'))})" if v.get("date") else "") + (f" {url}" if url else ""))
    if out.get("hashtags"):
        lines += ["", " ".join("#" + h.lstrip("#").replace(" ", "") for h in out["hashtags"])]
    return "\n".join(lines).strip()


def script_text(out: dict, with_refs: bool = False, sources: dict | None = None) -> str:
    parts = [out.get("hook", "")]
    for seg in out.get("segments", []):
        t = seg.get("text", "")
        if with_refs and seg.get("refs") and sources:
            t += " [" + ", ".join(sources[r]["name"] for r in seg["refs"] if r in sources) + "]"
        parts.append(t)
    parts.append(out.get("outro", ""))
    return "\n\n".join(p for p in parts if p)


def word_count(out: dict) -> int:
    return len(script_text(out).split())


def finalize(parsed: CreatorOut, m: Material) -> dict:
    out = parsed.model_dump()
    out["sources"] = m.sources
    out["description"] = description(out, m.sources)
    out["script"] = script_text(out)
    out["script_with_sources"] = script_text(out, True, m.sources)
    out["words"] = word_count(out)
    out["seconds_est"] = round(out["words"] / WORDS_PER_SECOND)
    out["material_title"] = m.title
    out["created"] = datetime.now(UTC).isoformat(timespec="seconds")
    return out
