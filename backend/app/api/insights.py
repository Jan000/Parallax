"""Einblicke: kostenlose Auswertungen über den Datenbestand (Aufmerksamkeit je Bubble, Akteurs-Netzwerk)."""
import time

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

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
