"""Einblicke: kostenlose Auswertungen über den Datenbestand (Aufmerksamkeit je Bubble, Akteurs-Netzwerk)."""
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings
from app.db.session import get_session
from app.insights import attention

router = APIRouter(tags=["insights"])

_CACHE: dict[tuple, tuple[float, dict]] = {}
_TTL_S = 600  # Auswertungen über Zehntausende Artikel: 10 min zwischenspeichern


async def _cached(key: tuple, make):
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _TTL_S:
        return hit[1]
    data = await make()
    if len(_CACHE) > 200:
        _CACHE.clear()
    _CACHE[key] = (time.monotonic(), data)
    return data


@router.get("/insights/topics")
async def topics(days: int = Query(7, ge=1, le=90), category: str | None = Query(None, max_length=32),
                 limit: int = Query(25, ge=5, le=60), s: AsyncSession = Depends(get_session)):
    """Heatmap Dachthemen × Bubbles: Anteil an der Berichterstattung jeder Bubble im Vergleich zum Durchschnitt."""
    return await _cached(("t", days, category, limit), lambda: attention.topics(s, days, category or None, limit))


@router.get("/insights/names")
async def names(days: int = Query(7, ge=1, le=30), persons: bool = True, limit: int = Query(25, ge=5, le=60),
                s: AsyncSession = Depends(get_session)):
    """Heatmap Namen × Bubbles (Personen per Heuristik oder alle erkannten Namen)."""
    return await _cached(("n", days, persons, limit), lambda: attention.names(s, days, persons, limit))


@router.get("/actors/insights")
async def actor(name: str = Query(min_length=2, max_length=80), days: int = Query(30, ge=1, le=365),
                limit: int = Query(100, ge=4, le=150), s: AsyncSession = Depends(get_session)):
    """Akteursseite: Netzwerk der Ko-Nennungen und Sichtbarkeit je Bubble (relativ zum Umfang der Bubble)."""
    return await _cached(("a", name.strip(), days, limit), lambda: attention.actor(s, name.strip(), days, limit))


# ---------------------------------------------------------------- KI-Aufbereitung
class InsightsAiSettings(BaseModel):
    enabled: bool


async def _ai_out(s, cfg) -> dict:
    n = (await s.execute(text(
        "select count(*) filter (where ai_at is not null), count(*) filter (where ner_label is not null) from entity_names"))).one()
    return {"enabled": cfg.insights_ai, "last_run_at": cfg.insights_ai_last_run_at.isoformat() if cfg.insights_ai_last_run_at else None,
            "last_status": cfg.insights_ai_last_status, "names_ai": n[0], "names_typed": n[1]}


@router.get("/settings/insights")
async def get_ai(s: AsyncSession = Depends(get_session)):
    return await _ai_out(s, await s.get(LlmSettings, 1))


@router.put("/settings/insights")
async def put_ai(body: InsightsAiSettings, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    cfg.insights_ai = body.enabled
    await s.commit()
    _CACHE.clear()
    return await _ai_out(s, cfg)


@router.post("/insights/normalize", status_code=202)
async def run_normalize(override_budget: bool = False):
    """Namen jetzt aufbereiten (sonst täglich 04:40)."""
    from procrastinate.exceptions import AlreadyEnqueued

    from app.jobs.tasks import entity_normalize

    try:
        await entity_normalize.defer_async(force=True, override_budget=override_budget)
    except AlreadyEnqueued:
        return {"status": "already_queued"}
    return {"status": "queued"}


@router.get("/actors/relations")
async def get_relations(name: str = Query(min_length=2, max_length=80), days: int = Query(30, ge=1, le=365),
                        s: AsyncSession = Depends(get_session)):
    """Gespeicherte KI-Beschreibung des Netzwerks oder – falls keine/veraltet – ein Kostenangebot."""
    from app.insights import relations

    data = await relations.get_cached(s, name.strip(), days)
    if data and data.get("status") == "running":
        return data
    # Kostenangebot je Stufe immer mitliefern (nur noch fehlende Paare; „Neu erstellen“ = Stufe ohne Bestand)
    cfg = await s.get(LlmSettings, 1)
    return {**(data or {"status": "none"}), **await relations.quote(s, cfg, name.strip(), days, data)}


@router.post("/actors/relations", status_code=202)
async def start_relations(name: str = Query(min_length=2, max_length=80), days: int = Query(30, ge=1, le=365),
                          override_budget: bool = False, level: str = Query("top", pattern="^(top|more|all)$"), refresh: bool = False,
                          s: AsyncSession = Depends(get_session)):
    from app.insights import relations
    from app.jobs.tasks import actor_relations

    cfg = await s.get(LlmSettings, 1)
    if not (cfg.enabled and cfg.insights_ai):
        raise HTTPException(409, "KI-Aufbereitung der Einblicke ist ausgeschaltet")
    cached = await relations.get_cached(s, name.strip(), days) or {}
    if cached.get("status") == "running":
        return {"status": "running"}
    keep = {k: v for k, v in cached.items() if k not in ("status", "detail", "stale")}
    await relations.save(s, name.strip(), days, {**({} if refresh else keep), "status": "running"})
    await actor_relations.defer_async(name=name.strip(), days=days, override_budget=override_budget, level=level, refresh=refresh)
    return {"status": "running"}
