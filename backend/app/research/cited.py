"""Zitierte Studien: Worauf berufen sich die Artikel einer Story, und wo ist das Original?

1. Ohne KI: Sätze mit Hinweisen auf Studien/Umfragen/Berichte aus den Artikeltexten sammeln.
2. Haiku: daraus die genannten Quellen bestimmen (Art, Urheber, Thema, was der Artikel als Ergebnis nennt).
3. Wissenschaftliche Studien in OpenAlex suchen; Haiku wählt den passenden Treffer (oder keinen).
Ergebnis landet in story_analyses.cited_studies; gebucht unter dem Budget der Belegprüfung.
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Article, LlmSettings, Source, StoryAnalysis
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

MENTION = re.compile(
    r"\b(Studie\w*|Untersuchung\w*|Umfrage\w*|Gutachten|Forscher\w*|Wissenschaftler\w*|Meta-?Analyse\w*|Erhebung\w*|"
    r"study|studies|survey|researchers?|scientists?|paper|report)\b", re.I)
MAX_SENTENCES = 40


class Ref(BaseModel):
    sentences: list[str] = Field(description="IDs der Sätze, die diese Quelle erwähnen, z. B. ['M3','M7']")
    kind: Literal["studie", "umfrage", "behoerdenbericht", "gutachten", "sonstiges"]
    by: str = Field(description="Urheber: Institut, Hochschule, Autorinnen/Autoren, Auftraggeber (soweit genannt)")
    topic: str = Field(description="Worum es geht, knapp")
    finding: str = Field(description="Was der Artikel als Ergebnis der Quelle wiedergibt, knapp")
    year: int | None = Field(None, description="Jahr, falls genannt oder erkennbar")
    author: str = Field("", description="Name einer genannten Autorin/eines Autors (nur Personen), sonst leer")
    institution: str = Field("", description="Genanntes Institut/Hochschule, sonst leer")
    query: str = Field(description="Englische Suchbegriffe für eine Literaturdatenbank (nur bei kind=studie), sonst leer")


class Refs(BaseModel):
    refs: list[Ref]


class Pick(BaseModel):
    ref: int = Field(description="Nummer der Quelle (R1 → 1)")
    candidate: int | None = Field(None, description="Nummer des passenden Treffers (1–5) oder null, wenn keiner sicher passt")


class Picks(BaseModel):
    picks: list[Pick]


REF_PROMPT = """Du erhältst nummerierte Sätze (M1, M2, …) aus Nachrichtenartikeln zu einem Ereignis. Bestimme, auf welche Studien, Umfragen, Behördenberichte oder Gutachten sich die Sätze berufen.
- Fasse Sätze zusammen, die dieselbe Quelle meinen.
- Nur konkrete Quellen (mit erkennbarem Urheber oder Thema); allgemeine Floskeln wie „Studien zeigen“ ohne Bezug weglassen.
- „finding“ gibt wieder, was der Artikel behauptet – nicht dein Wissen.
- Höchstens 6 Quellen, die wichtigsten zuerst."""

PICK_PROMPT = """Du ordnest in Nachrichten erwähnte Studien den Treffern einer Literaturdatenbank zu. Wähle je Quelle den Treffer, der nach Urheber, Thema und Jahr eindeutig dieselbe Arbeit ist; im Zweifel null. Eine thematisch ähnliche, aber andere Arbeit ist KEIN Treffer."""


def mentions(arts: list[tuple[int, str, str]]) -> list[tuple[str, int, str, str]]:
    """(M-ID, article_id, Quellenname, Satz) für Sätze mit Studienhinweis."""
    out, seen = [], set()
    for aid, name, text in arts:
        for sent in re.split(r"(?<=[.!?])\s+", text or ""):
            s = sent.strip()
            if 40 <= len(s) <= 600 and MENTION.search(s) and s not in seen:
                seen.add(s)
                out.append((f"M{len(out) + 1}", aid, name, s))
                if len(out) >= MAX_SENTENCES:
                    return out
    return out


async def link_studies(analysis_id: int) -> list[dict] | None:
    from app.llm.client import structured_call
    from app.research import studies
    from app.verify.evidence import PURPOSE, spent_today

    async with SessionLocal() as s:
        an = await s.get(StoryAnalysis, analysis_id)
        if an is None:
            return None
        cfg = await s.get(LlmSettings, 1)
        rows = (await s.execute(
            select(Article.id, Source.name, Article.title, Article.lead, Article.body_text)
            .join(Source, Source.id == Article.source_id).where(Article.id.in_(an.input_article_ids or [0]))
        )).all()
        found = mentions([(r[0], r[1], " ".join(x for x in (r[2], r[3], r[4]) if x)) for r in rows])
        result: list[dict] = []
        if found and await spent_today(s) < cfg.verify_daily_budget_eur:
            user = "\n".join(f"{mid} [{name}] {sent}" for mid, _aid, name, sent in found)
            res = await structured_call(s, cfg, system=REF_PROMPT, user=user, schema=Refs, purpose=PURPOSE, ref_id=an.story_id,
                                        model=cfg.verify_model, max_tokens=8000, effort="low", expected_output_tokens=900, budget_mode="ignore")
            by_mid = {mid: (aid, name, sent) for mid, aid, name, sent in found}
            refs = res.parsed.refs if res.status == "ok" and res.parsed else []
            cands: list[list[dict]] = []
            for r in refs:
                c: list[dict] = []
                if r.kind == "studie" and r.query.strip():
                    fy = (r.year - 2) if r.year else None
                    try:
                        # erst gezielt über Autor bzw. Institution, dann allgemein
                        if r.author.strip() or r.institution.strip():
                            c = await studies.search_by(s, r.query, author=r.author.strip() or None, institution=r.institution.strip() or None, from_year=fy)
                        if len(c) < 3:
                            c += [x for x in (await studies.search(s, r.query, from_year=fy, limit=3))["studies"] if x["id"] not in {y["id"] for y in c}]
                        c = c[:5]
                    except studies.StudyError:
                        pass
                cands.append(c)
            picks: dict[int, int | None] = {}
            if any(cands):
                lines = []
                for i, (r, c) in enumerate(zip(refs, cands), 1):
                    if c:
                        lines.append(f"R{i}: {r.by} – {r.topic} ({r.year or 'Jahr unbekannt'}); laut Artikel: {r.finding}")
                        for j, x in enumerate(c, 1):
                            lines.append(f"  {j}) {x.get('title')} ({x.get('year')}; {', '.join(x.get('authors') or [])}; {', '.join(x.get('institutions') or [])})")
                pr = await structured_call(s, cfg, system=PICK_PROMPT, user="\n".join(lines), schema=Picks, purpose=PURPOSE, ref_id=an.story_id,
                                           model=cfg.verify_model, max_tokens=4000, effort="low", expected_output_tokens=200, budget_mode="ignore")
                if pr.status == "ok" and pr.parsed:
                    picks = {p.ref: p.candidate for p in pr.parsed.picks}
            from app.db.models import Study

            for i, (r, c) in enumerate(zip(refs, cands), 1):
                src = [by_mid[m] for m in r.sentences if m in by_mid]
                entry = {"kind": r.kind, "by": r.by, "topic": r.topic, "finding": r.finding, "year": r.year,
                         "mentions": [{"article_id": aid, "source": name, "quote": sent[:400]} for aid, name, sent in src[:3]]}
                k = picks.get(i)
                if k and 1 <= k <= len(c):
                    x = c[k - 1]
                    db_id = await s.scalar(select(Study.id).where(Study.openalex_id == x["id"].upper()))
                    entry["study"] = {"id": x["id"], "db_id": db_id, "title": x.get("title"), "year": x.get("year"), "url": x.get("url"),
                                      "venue": x.get("venue"), "evidence": x.get("evidence"), "type": x.get("type")}
                result.append(entry)
        an.cited_studies = {"checked_at": datetime.now(UTC).isoformat(timespec="seconds"), "items": result}
        await s.commit()
        log.info("cited studies %s: %d Quellen, %d zugeordnet", analysis_id, len(result), sum(1 for x in result if x.get("study")))
        return result
