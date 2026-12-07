"""Audio-Briefings: Liste, Abruf (inkl. Sprechtext), manuelles Briefing mit Kostenangebot, Einstellungen."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Briefing, LlmSettings, Story, StoryAnalysis
from app.db.session import get_session

router = APIRouter(tags=["briefings"])


def _out(b: Briefing) -> dict:
    return {"id": b.id, "title": b.title, "status": b.status, "trigger": b.trigger, "period_start": b.period_start, "period_end": b.period_end,
            "minutes": b.minutes, "model": b.model, "cost_eur": float(b.cost_eur or 0), "error": b.error, "heard": b.heard_at is not None,
            "sections": len(b.sections or []), "created_at": b.created_at}


@router.get("/briefings")
async def list_briefings(limit: int = 30, s: AsyncSession = Depends(get_session)):
    rows = (await s.scalars(select(Briefing).where(Briefing.status != "empty").order_by(Briefing.id.desc()).limit(min(limit, 100)))).all()
    return [_out(b) for b in rows]


@router.get("/briefings/{briefing_id}")
async def get_briefing(briefing_id: int, s: AsyncSession = Depends(get_session)):
    from app.speech.text import briefing_speech

    b = await s.get(Briefing, briefing_id)
    if b is None:
        raise HTTPException(404)
    titles: dict[int, str] = {}
    if b.story_ids:
        for st in (await s.scalars(select(Story).where(Story.id.in_(b.story_ids)))).all():
            titles[st.id] = st.title or ""
        for a in (await s.scalars(select(StoryAnalysis).where(StoryAnalysis.story_id.in_(b.story_ids)).order_by(StoryAnalysis.id))).all():
            titles[a.story_id] = a.neutral_headline
    out = _out(b) | {"sections": b.sections, "stories": [{"id": i, "title": titles.get(i, "")} for i in b.story_ids if i in titles]}
    out["speech"] = briefing_speech({"id": b.id, "title": b.title, "sections": b.sections})
    return out


@router.post("/briefings/{briefing_id}/heard", status_code=204)
async def mark_heard(briefing_id: int, s: AsyncSession = Depends(get_session)):
    b = await s.get(Briefing, briefing_id)
    if b is None:
        raise HTTPException(404)
    b.heard_at = b.heard_at or datetime.now(UTC)
    await s.commit()


@router.delete("/briefings/{briefing_id}", status_code=204)
async def delete_briefing(briefing_id: int, s: AsyncSession = Depends(get_session)):
    await s.execute(delete(Briefing).where(Briefing.id == briefing_id))
    await s.commit()


class Period(BaseModel):
    hours: int | None = Field(None, ge=1, le=24 * 14, description="Zeitraum bis jetzt in Stunden")
    start: datetime | None = None
    end: datetime | None = None
    minutes: int | None = Field(None, ge=1, le=20)

    def range(self) -> tuple[datetime, datetime]:
        end = self.end or datetime.now(UTC)
        start = self.start or end - timedelta(hours=self.hours or 24)
        if start >= end:
            raise HTTPException(400, "Zeitraum ungültig")
        if end - start > timedelta(days=14):
            raise HTTPException(400, "Höchstens 14 Tage")
        return start, end


class CreateIn(Period):
    model: str | None = None
    override_budget: bool = False


@router.post("/briefings/preview")
async def preview(body: Period):
    from app.briefing.generate import preview as pv

    start, end = body.range()
    return await pv(start, end, body.minutes)


@router.post("/briefings", status_code=202)
async def create(body: CreateIn, s: AsyncSession = Depends(get_session)):
    from app.jobs.tasks import run_briefing
    from app.llm.client import api_key_configured
    from app.llm.pricing import DEFAULT_PRICES

    if not api_key_configured():
        raise HTTPException(409, "Auf dem Server ist kein ANTHROPIC_API_KEY gesetzt")
    if body.model and body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    cfg = await s.get(LlmSettings, 1)
    start, end = body.range()
    b = Briefing(trigger="manual", period_start=start, period_end=end, status="running", minutes=body.minutes or cfg.briefing_minutes,
                 model=body.model or cfg.briefing_model)
    s.add(b)
    await s.commit()
    await run_briefing.defer_async(briefing_id=b.id, model=body.model or None, override_budget=body.override_budget)
    return _out(b)


@router.post("/briefings/{briefing_id}/retry", status_code=202)
async def retry(briefing_id: int, override_budget: bool = False, s: AsyncSession = Depends(get_session)):
    """Fehlgeschlagenes Briefing mit demselben Zeitraum neu erzeugen, z. B. nach „Tagesbudget erreicht“ mit override_budget."""
    from app.jobs.tasks import run_briefing

    b = await s.get(Briefing, briefing_id)
    if b is None:
        raise HTTPException(404)
    if b.status != "failed":
        raise HTTPException(409, "Nur fehlgeschlagene Briefings lassen sich neu erzeugen")
    b.status, b.error = "running", None
    await s.commit()
    await run_briefing.defer_async(briefing_id=b.id, model=b.model or None, override_budget=override_budget)
    return _out(b)


# ---------------------------------------------------------------- Einstellungen
class BriefingSettings(BaseModel):
    enabled: bool
    times: list[str]
    interval_h: int = Field(ge=0, le=12)
    from_hour: int = Field(ge=0, le=23)
    to_hour: int = Field(ge=1, le=24)
    minutes: int = Field(ge=1, le=20)
    categories: list[str]
    dossiers: bool
    favorites: bool
    model: str
    daily_budget_eur: float = Field(ge=0, le=5)


async def _settings(s: AsyncSession, cfg: LlmSettings) -> dict:
    from app.briefing.generate import status

    return {
        "settings": {"enabled": cfg.briefing_enabled, "times": cfg.briefing_times, "interval_h": cfg.briefing_interval_h,
                     "from_hour": cfg.briefing_from_hour, "to_hour": cfg.briefing_to_hour, "minutes": cfg.briefing_minutes,
                     "categories": cfg.briefing_categories, "dossiers": cfg.briefing_dossiers, "favorites": cfg.briefing_favorites,
                     "model": cfg.briefing_model, "daily_budget_eur": float(cfg.briefing_daily_budget_eur)},
        "status": await status(s, cfg),
    }


@router.get("/settings/briefings")
async def get_settings(s: AsyncSession = Depends(get_session)):
    return await _settings(s, await s.get(LlmSettings, 1))


@router.put("/settings/briefings")
async def put_settings(body: BriefingSettings, s: AsyncSession = Depends(get_session)):
    from app.llm.pricing import DEFAULT_PRICES

    if body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    times = sorted({t for t in body.times if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t)})
    if body.enabled and not body.interval_h and not times:
        raise HTTPException(400, "Mindestens eine Uhrzeit oder einen Takt angeben")
    cfg = await s.get(LlmSettings, 1)
    cfg.briefing_enabled, cfg.briefing_times, cfg.briefing_interval_h = body.enabled, times, body.interval_h
    cfg.briefing_from_hour, cfg.briefing_to_hour, cfg.briefing_minutes = body.from_hour, max(body.to_hour, body.from_hour + 1), body.minutes
    cfg.briefing_categories, cfg.briefing_dossiers, cfg.briefing_favorites = body.categories, body.dossiers, body.favorites
    cfg.briefing_model, cfg.briefing_daily_budget_eur = body.model, Decimal(str(body.daily_budget_eur))
    await s.commit()
    return await _settings(s, cfg)
