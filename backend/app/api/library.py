"""Bibliothek: favorisierte Themen, gespeicherte Storys, alle Analysen, kompletter Verlauf kostenpflichtiger Aufrufe."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import FavoriteTopic, LlmUsage, SavedStory, Story, StoryAnalysis, TopicAnalysis
from app.db.session import get_session

router = APIRouter(tags=["library"])


# ---------- Favorisierte Themen ----------
class FavoriteIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    label: str | None = None
    days: int = Field(7, ge=1, le=365)


class FavoriteOut(BaseModel):
    id: int
    query: str
    label: str | None
    days: int
    created_at: datetime
    new_stories_24h: int = 0


@router.get("/favorites", response_model=list[FavoriteOut])
async def list_favorites(s: AsyncSession = Depends(get_session)):
    from app.llm.topics import prefix_tsquery

    favs = (await s.scalars(select(FavoriteTopic).order_by(FavoriteTopic.created_at.desc()))).all()
    out = []
    for f in favs:
        tsq = prefix_tsquery(f.query)
        n = 0
        if tsq:
            n = await s.scalar(
                text(
                    """SELECT count(DISTINCT a.story_id) FROM articles a JOIN stories st ON st.id = a.story_id
                       WHERE st.status = 'active' AND st.source_count >= 2 AND a.fetched_at >= now() - interval '24 hours'
                         AND a.tsv @@ to_tsquery('simple', :q)"""
                ),
                {"q": tsq},
            )
        out.append(FavoriteOut(id=f.id, query=f.query, label=f.label, days=f.days, created_at=f.created_at, new_stories_24h=n or 0))
    return out


@router.post("/favorites", response_model=FavoriteOut, status_code=201)
async def add_favorite(body: FavoriteIn, s: AsyncSession = Depends(get_session)):
    existing = await s.scalar(select(FavoriteTopic).where(func.lower(FavoriteTopic.query) == body.query.strip().lower()))
    if existing:
        return FavoriteOut(id=existing.id, query=existing.query, label=existing.label, days=existing.days, created_at=existing.created_at)
    f = FavoriteTopic(query=body.query.strip(), label=body.label, days=body.days)
    s.add(f)
    await s.commit()
    await s.refresh(f)
    return FavoriteOut(id=f.id, query=f.query, label=f.label, days=f.days, created_at=f.created_at)


@router.delete("/favorites/{fav_id}", status_code=204)
async def delete_favorite(fav_id: int, s: AsyncSession = Depends(get_session)):
    f = await s.get(FavoriteTopic, fav_id)
    if f:
        await s.delete(f)
        await s.commit()


# ---------- Gespeicherte Storys ----------
@router.put("/saved/{story_id}", status_code=204)
async def save_story(story_id: int, s: AsyncSession = Depends(get_session)):
    st = await s.get(Story, story_id)
    if st is None:
        raise HTTPException(404)
    while st.status == "merged" and st.merged_into:  # immer die aktuelle Story merken
        st = await s.get(Story, st.merged_into)
    await s.execute(insert(SavedStory).values(story_id=st.id).on_conflict_do_nothing())
    await s.commit()


@router.delete("/saved/{story_id}", status_code=204)
async def unsave_story(story_id: int, s: AsyncSession = Depends(get_session)):
    sv = await s.get(SavedStory, story_id)
    if sv:
        await s.delete(sv)
        await s.commit()


# ---------- Alle Analysen ----------
@router.get("/analyses")
async def list_analyses(
    kind: str = Query("all", description="all | story | topic"),
    limit: int = Query(50, le=200),
    before: datetime | None = Query(None, description="nur Analysen vor diesem Zeitpunkt (Blättern)"),
    s: AsyncSession = Depends(get_session),
):
    items: list[dict] = []
    if kind in ("all", "story"):
        q = (
            select(StoryAnalysis, LlmUsage.cost_eur, LlmUsage.duration_ms, Story.title)
            .join(Story, Story.id == StoryAnalysis.story_id)
            .outerjoin(LlmUsage, LlmUsage.id == StoryAnalysis.usage_id)
            .order_by(StoryAnalysis.created_at.desc())
            .limit(limit)
        )
        if before:
            q = q.where(StoryAnalysis.created_at < before)
        for a, cost, dur, title in (await s.execute(q)).all():
            items.append(
                {
                    "kind": "story", "id": a.id, "ref_id": a.story_id, "title": a.neutral_headline, "subtitle": title,
                    "model": a.model, "cost_eur": float(cost) if cost is not None else None, "duration_ms": dur,
                    "created_at": a.created_at, "status": "done", "version": a.version,
                }
            )
    if kind in ("all", "topic"):
        q = select(TopicAnalysis).order_by(TopicAnalysis.created_at.desc()).limit(limit)
        if before:
            q = q.where(TopicAnalysis.created_at < before)
        for t in (await s.scalars(q)).all():
            items.append(
                {
                    "kind": "topic", "id": t.id, "ref_id": t.id, "title": (t.result or {}).get("title") or t.query,
                    "subtitle": f"Thema „{t.query}“ · {t.days} Tage · {t.depth}", "model": t.model,
                    "cost_eur": float(t.cost_eur) if t.cost_eur is not None else None, "duration_ms": None,
                    "created_at": t.created_at, "status": t.status, "version": None,
                }
            )
    items.sort(key=lambda x: x["created_at"], reverse=True)
    items = items[:limit]
    return {"items": items, "next_before": items[-1]["created_at"] if len(items) == limit else None}


# ---------- Kompletter Verlauf ----------
PURPOSE_LABEL = {"story_analysis": "Story-Analyse", "topic_analysis": "Themen-Analyse", "dossier_update": "Dossier-Update"}


@router.get("/usage/history")
async def usage_history(
    paid_only: bool = Query(True, description="nur Aufrufe mit Kosten (sonst auch gesperrte/geschätzte Versuche)"),
    limit: int = Query(50, le=200),
    before_id: int | None = Query(None),
    s: AsyncSession = Depends(get_session),
):
    cond = [LlmUsage.cost_usd > 0] if paid_only else []
    q = select(LlmUsage).where(*cond).order_by(LlmUsage.id.desc()).limit(limit)
    if before_id:
        q = q.where(LlmUsage.id < before_id)
    rows = (await s.scalars(q)).all()

    # Bezeichnungen für die verknüpften Objekte (Story-Titel / Thema)
    story_ids = {r.ref_id for r in rows if r.purpose == "story_analysis" and r.ref_id}
    topic_ids = {r.ref_id for r in rows if r.purpose == "topic_analysis" and r.ref_id}
    stories = dict((await s.execute(select(Story.id, Story.title).where(Story.id.in_(story_ids or {0})))).all())
    topics = dict((await s.execute(select(TopicAnalysis.id, TopicAnalysis.query).where(TopicAnalysis.id.in_(topic_ids or {0})))).all())

    totals = (
        await s.execute(
            select(func.count(), func.coalesce(func.sum(LlmUsage.cost_eur), 0), func.coalesce(func.sum(LlmUsage.cost_usd), 0),
                   func.coalesce(func.sum(LlmUsage.tokens_in + LlmUsage.cache_read_tokens + LlmUsage.cache_write_tokens), 0),
                   func.coalesce(func.sum(LlmUsage.tokens_out), 0)).where(LlmUsage.cost_usd > 0)
        )
    ).one()
    return {
        "totals": {"calls": totals[0], "cost_eur": float(totals[1]), "cost_usd": float(totals[2]), "tokens_in": int(totals[3]), "tokens_out": int(totals[4])},
        "items": [
            {
                "id": r.id,
                "ts": r.ts,
                "purpose": r.purpose,
                "purpose_label": PURPOSE_LABEL.get(r.purpose, r.purpose),
                "ref_id": r.ref_id,
                "ref_label": stories.get(r.ref_id) if r.purpose == "story_analysis" else topics.get(r.ref_id) if r.purpose == "topic_analysis" else None,
                "model": r.model,
                "served_model": r.served_model,
                "status": r.status,
                "tokens_in": r.tokens_in + r.cache_read_tokens + r.cache_write_tokens,
                "tokens_out": r.tokens_out,
                "cost_eur": float(r.cost_eur),
                "cost_usd": float(r.cost_usd),
                "duration_ms": r.duration_ms,
                "detail": r.detail,
            }
            for r in rows
        ],
        "next_before_id": rows[-1].id if len(rows) == limit else None,
    }

