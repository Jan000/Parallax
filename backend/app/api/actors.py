"""Akteursprofile (Personen, Parteien, Organisationen) aus den eigenen Artikeln."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.research import actors

router = APIRouter(tags=["actors"])


@router.get("/actors")
async def suggest(q: str = Query("", max_length=80), s: AsyncSession = Depends(get_session)):
    """Häufig genannte Akteure der letzten 14 Tage, optional gefiltert (für Suche/Vorschläge)."""
    rows = (await s.execute(text(
        "select e, count(*) n from articles, unnest(entities) e where fetched_at > now() - interval '14 days' "
        "and length(e) > 2 and (:q = '' or e ilike :like) group by e order by n desc limit 30"
    ), {"q": q, "like": f"%{q}%"})).all()
    return [{"name": r[0], "mentions": r[1]} for r in rows]


@router.get("/actors/profile")
async def get_profile(name: str = Query(min_length=2, max_length=80), days: int = Query(30, ge=1, le=365), extra: bool = True,
                      s: AsyncSession = Depends(get_session)):
    p = await actors.profile(s, name, days)
    if extra:
        p.update(await actors.enrich(name))
    return p
