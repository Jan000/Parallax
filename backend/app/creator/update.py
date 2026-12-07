"""Hinweis bei Überholung: Ist ein Video als veröffentlicht markiert und gibt es zu seinem Material eine neuere
Story- oder Themen-Analyse, vergleicht ein kleines Modell die Aussagen des Videos mit dem neuen Stand.

Ergebnis in creator_outputs.freshness:
{"checked_at", "compared": ["story:12", …], "outdated": [{statement, problem, now}], "correction", "found_at"?, "cost_eur"}
found_at ist gesetzt, wenn etwas überholt ist; /notifications meldet es dann einmal ans Handy.
Geprüft werden Videos der letzten WINDOW_DAYS Tage, je neuer Analyse nur einmal.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.db.models import CreatorOutput, LlmSettings, StoryAnalysis, TopicAnalysis
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

WINDOW_DAYS = 30
MODEL = "claude-haiku-5-5"
PURPOSE = "creator_update"


class Outdated(BaseModel):
    statement: str = Field(description="Aussage aus dem Video (wörtlich oder knapp)")
    problem: str = Field(description="Was sich geändert hat: überholt, widerlegt oder wesentlich ergänzungsbedürftig")
    now: str = Field(description="Neuer Stand laut Material, mit Urheber bei Behauptungen")


class UpdateOut(BaseModel):
    outdated: list[Outdated] = Field(default_factory=list)
    correction: str = Field("", description="Kurzer, neutraler Update-Kommentar zum Anpinnen (max. 300 Zeichen); leer, wenn nichts überholt ist")


SYSTEM = """Ein kurzes Nachrichtenvideo wurde veröffentlicht. Seitdem gibt es einen neueren Analysestand.
Vergleiche die Aussagen des Videos mit dem neuen Material. Liste nur Aussagen, die laut neuem Material ausdrücklich überholt
(z. B. neue Zahl, Ereignis inzwischen eingetreten oder abgesagt), widerlegt oder wesentlich ergänzungsbedürftig sind.
Neue Entwicklungen, die keiner Aussage des Videos widersprechen, gehören nicht dazu. Im Zweifel nichts listen.
Ist etwas überholt, formuliere einen kurzen, neutralen Update-Kommentar zum Anpinnen („Update vom TT.MM.: …“), ohne Wertung.
Schreibe auf Deutsch."""


async def newer_parts(s, result: dict) -> list[tuple[str, int, int]]:
    """(Art, Referenz-ID für collect, ID der neueren Analyse) für jeden Material-Teil mit neuerer Analyse."""
    out = []
    for p in (result.get("basis") or {}).get("parts") or []:
        if p.get("kind") == "story" and p.get("analysis_id"):
            nid = await s.scalar(select(func.max(StoryAnalysis.id)).where(StoryAnalysis.story_id == p["id"]))
            if nid and nid > p["analysis_id"]:
                out.append(("story", p["id"], nid))
        elif p.get("kind") == "topic" and p.get("analysis_id"):
            t = await s.get(TopicAnalysis, p["analysis_id"])
            if t is None:
                continue
            nid = await s.scalar(
                select(TopicAnalysis.id).where(func.lower(TopicAnalysis.query) == t.query.lower(), TopicAnalysis.status == "done",
                                               TopicAnalysis.created_at > t.created_at).order_by(TopicAnalysis.created_at.desc()).limit(1)
            )
            if nid:
                out.append(("topic", nid, nid))
    return out


def video_statements(r: dict) -> str:
    lines = [f"- {s.get('text', '')}" for s in r.get("segments") or []]
    lines += [f"- Karte ({c.get('status')}): {c.get('big', '') + ' ' if c.get('big') else ''}{c.get('text', '')}" for c in r.get("cards") or []]
    return "\n".join(lines)


async def check_one(s, cfg: LlmSettings, x: CreatorOutput) -> dict | None:
    from app.creator.generate import Material, collect, material_text
    from app.llm.client import structured_call

    newer = await newer_parts(s, x.result or {})
    if not newer:
        return None
    keys = sorted(f"{k}:{aid}" for k, _ref, aid in newer)
    if (x.freshness or {}).get("compared") == keys:
        return None  # dieser Stand wurde schon verglichen
    m = Material()
    for kind, ref, _aid in newer:
        try:
            part = await collect(s, kind, ref)
        except ValueError:
            continue
        m.lines += part.lines
        m.sources.update({k: v for k, v in part.sources.items() if k not in m.sources})
        m.stand = max(filter(None, (m.stand, part.stand)), default=None)
    if not m.lines:
        return None
    pub = x.published_at or x.created_at
    user = (f"Veröffentlicht am {pub.astimezone():%d.%m.%Y}. Aussagen des Videos:\n{video_statements(x.result)}\n\n"
            f"Neues Material:\n{material_text(m)}")
    res = await structured_call(s, cfg, system=SYSTEM, user=user, schema=UpdateOut, purpose=PURPOSE, ref_id=x.id, model=MODEL,
                                max_tokens=6000, effort="low", expected_output_tokens=600, budget_mode="ignore")
    fr: dict = {"checked_at": datetime.now(UTC).isoformat(timespec="seconds"), "compared": keys, "cost_eur": float(res.cost_eur or 0),
                "status": res.status}
    if res.status == "ok" and res.parsed:
        fr["outdated"] = [o.model_dump() for o in res.parsed.outdated]
        fr["correction"] = res.parsed.correction if res.parsed.outdated else ""
        if res.parsed.outdated:
            fr["found_at"] = fr["checked_at"]
    x.freshness = fr
    await s.commit()
    return fr


async def check_published(limit: int = 10) -> int:
    """Veröffentlichte Videos der letzten WINDOW_DAYS Tage gegen neuere Analysen prüfen (periodischer Job)."""
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        since = datetime.now(UTC) - timedelta(days=WINDOW_DAYS)
        rows = (await s.scalars(select(CreatorOutput).where(CreatorOutput.status == "published", CreatorOutput.published_at >= since)
                                .order_by(CreatorOutput.published_at.desc()).limit(50))).all()
        n = 0
        for x in rows:
            if n >= limit:
                break
            try:
                if await check_one(s, cfg, x) is not None:
                    n += 1
            except Exception:
                log.exception("creator update %s failed", x.id)
                await s.rollback()
        return n
