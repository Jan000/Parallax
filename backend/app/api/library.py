"""Bibliothek: favorisierte Themen, gespeicherte Storys, alle Analysen, kompletter Verlauf kostenpflichtiger Aufrufe."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import Article, FavoriteTopic, LlmUsage, SavedStory, Story, StoryAnalysis, TopicAnalysis
from app.db.session import get_session


def _depth_label(key: str | None) -> str:
    """Anzeigename der Analysetiefe (z. B. „Gründlich“ statt des Schlüssels „gruendlich“)."""
    from app.llm.topics import DEPTHS
    d = DEPTHS.get(key or "")
    return d.label if d else (key or "")


router = APIRouter(tags=["library"])


# ---------- Favorisierte Themen ----------
class FavoriteIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    label: str | None = None
    days: int = Field(7, ge=1, le=365)


class FavoriteSettings(BaseModel):
    auto_stories: bool = False
    story_model: str | None = None
    story_effort: str | None = None
    story_min_sources: int = 3
    story_per_day: int = 5
    auto_report: bool = False
    report_every_h: int = 24
    report_hour: int = 7
    report_depth: str = "standard"
    report_model: str | None = None


class FavoriteOut(FavoriteSettings):
    id: int
    query: str
    label: str | None
    days: int
    created_at: datetime
    new_stories_24h: int = 0
    stories_today: int = 0
    next_report_at: datetime | None = None
    last_report_id: int | None = None
    last_report_status: str | None = None


class FavoriteUpdate(BaseModel):
    query: str | None = Field(None, min_length=2, max_length=300)
    label: str | None = None
    days: int | None = Field(None, ge=1, le=365)
    auto_stories: bool | None = None
    story_model: str | None = None
    story_effort: Literal["", "low", "medium", "high"] | None = None  # "" = global
    story_min_sources: int | None = Field(None, ge=2, le=50)
    story_per_day: int | None = Field(None, ge=1, le=100)
    auto_report: bool | None = None
    report_every_h: int | None = None
    report_hour: int | None = Field(None, ge=0, le=23)
    report_depth: Literal["kompakt", "standard", "gruendlich", "maximal"] | None = None
    report_model: str | None = None


async def _fav_out(s: AsyncSession, f: FavoriteTopic, new_24h: int = 0) -> FavoriteOut:
    from app.llm import schedule
    from app.llm.budget import TZ, period_starts

    day0, _ = period_starts()
    today = await s.scalar(
        select(func.count()).select_from(StoryAnalysis).where(StoryAnalysis.favorite_id == f.id, StoryAnalysis.created_at >= day0)
    )
    last = (await s.execute(
        select(TopicAnalysis.id, TopicAnalysis.status).where(TopicAnalysis.favorite_id == f.id).order_by(TopicAnalysis.created_at.desc()).limit(1)
    )).first()
    nxt = None
    if f.auto_report:
        now = datetime.now(UTC).astimezone(TZ)
        nxt = schedule.next_report(now, f.report_hour, f.report_every_h, f.report_last_at.astimezone(TZ) if f.report_last_at else None)
    return FavoriteOut(
        **{k: getattr(f, k) for k in FavoriteSettings.model_fields},
        id=f.id, query=f.query, label=f.label, days=f.days, created_at=f.created_at, new_stories_24h=new_24h,
        stories_today=today or 0, next_report_at=nxt,
        last_report_id=last[0] if last else None, last_report_status=last[1] if last else None,
    )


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
        out.append(await _fav_out(s, f, n or 0))
    return out


@router.patch("/favorites/{fav_id}", response_model=FavoriteOut)
async def update_favorite(fav_id: int, body: FavoriteUpdate, s: AsyncSession = Depends(get_session)):
    """Thema bearbeiten inkl. Automatik (Story-Analysen zum Thema, regelmäßiger Lagebericht)."""
    from app.llm.pricing import DEFAULT_PRICES
    from app.llm.schedule import REPORT_EVERY_H

    f = await s.get(FavoriteTopic, fav_id)
    if f is None:
        raise HTTPException(404)
    data = body.model_dump(exclude_unset=True)
    for k in ("story_model", "report_model", "story_effort"):  # "" = Standard (Einstellungen) → NULL
        if data.get(k) == "":
            data[k] = None
    for k in ("story_model", "report_model"):
        if data.get(k) and data[k] not in DEFAULT_PRICES:
            raise HTTPException(400, f"Unbekanntes Modell: {data[k]}")
    if "report_every_h" in data and data["report_every_h"] not in REPORT_EVERY_H:
        raise HTTPException(422, f"Berichtsintervall muss einer von {REPORT_EVERY_H} Stunden sein")
    if "query" in data:
        data["query"] = data["query"].strip()
    for k, v in data.items():
        setattr(f, k, v)
    await s.commit()
    return await _fav_out(s, f)


@router.post("/favorites", response_model=FavoriteOut, status_code=201)
async def add_favorite(body: FavoriteIn, s: AsyncSession = Depends(get_session)):
    existing = await s.scalar(select(FavoriteTopic).where(func.lower(FavoriteTopic.query) == body.query.strip().lower()))
    if existing:
        return await _fav_out(s, existing)
    f = FavoriteTopic(query=body.query.strip(), label=body.label, days=body.days)
    s.add(f)
    await s.commit()
    await s.refresh(f)
    return await _fav_out(s, f)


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
_newer = aliased(StoryAnalysis)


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
            select(
                StoryAnalysis, LlmUsage.cost_eur, LlmUsage.duration_ms, Story.title,
                # Aktualität: seither eingegangene Artikel bzw. neuere Version derselben Story
                select(func.count(Article.id)).where(
                    Article.story_id == StoryAnalysis.story_id, Article.fetched_at > StoryAnalysis.created_at,
                    ~(Article.id == func.any(StoryAnalysis.input_article_ids)),
                ).correlate(StoryAnalysis).scalar_subquery().label("new_articles"),
                select(func.count()).select_from(_newer).where(
                    _newer.story_id == StoryAnalysis.story_id, _newer.version > StoryAnalysis.version
                ).correlate(StoryAnalysis).scalar_subquery().label("newer"),
            )
            .join(Story, Story.id == StoryAnalysis.story_id)
            .outerjoin(LlmUsage, LlmUsage.id == StoryAnalysis.usage_id)
            .order_by(StoryAnalysis.created_at.desc())
            .limit(limit)
        )
        if before:
            q = q.where(StoryAnalysis.created_at < before)
        for a, cost, dur, title, new_articles, newer in (await s.execute(q)).all():
            items.append(
                {
                    "kind": "story", "id": a.id, "ref_id": a.story_id, "title": a.neutral_headline, "subtitle": title,
                    "model": a.model, "cost_eur": float(cost) if cost is not None else None, "duration_ms": dur,
                    "created_at": a.created_at, "status": "done", "version": a.version, "trigger": a.trigger,
                    "new_articles": new_articles or 0, "superseded": bool(newer),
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
                    "subtitle": f"Thema „{t.query}“ · {t.days} Tage · {_depth_label(t.depth)}", "model": t.model,
                    "cost_eur": float(t.cost_eur) if t.cost_eur is not None else None, "duration_ms": None,
                    "created_at": t.created_at, "status": t.status, "version": None,
                    "trigger": "topic" if t.favorite_id else "manual",
                }
            )
    items.sort(key=lambda x: x["created_at"], reverse=True)
    items = items[:limit]
    return {"items": items, "next_before": items[-1]["created_at"] if len(items) == limit else None}


# ---------- Kompletter Verlauf ----------
PURPOSE_LABEL = {
    "story_analysis": "Story-Analyse", "topic_analysis": "Themen-Analyse", "dossier_update": "Dossier-Update", "story_grouping": "Themen-Gruppierung",
    "translation": "Übersetzung Gedankengang", "chat": "Recherche-Assistent", "briefing": "Audio-Briefing",
}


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
    dossier_ids = {r.ref_id for r in rows if r.purpose == "dossier_update" and r.ref_id}
    chat_ids = {r.ref_id for r in rows if r.purpose == "chat" and r.ref_id}
    stories = dict((await s.execute(select(Story.id, Story.title).where(Story.id.in_(story_ids or {0})))).all())
    topics = dict((await s.execute(select(TopicAnalysis.id, TopicAnalysis.query).where(TopicAnalysis.id.in_(topic_ids or {0})))).all())
    from app.db.models import Dossier

    dossier_names = dict((await s.execute(select(Dossier.id, Dossier.name).where(Dossier.id.in_(dossier_ids or {0})))).all())
    from app.db.models import ChatSession

    chat_titles = dict((await s.execute(select(ChatSession.id, ChatSession.title).where(ChatSession.id.in_(chat_ids or {0})))).all())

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
                "ref_label": stories.get(r.ref_id) if r.purpose == "story_analysis" else topics.get(r.ref_id) if r.purpose == "topic_analysis"
                else dossier_names.get(r.ref_id) if r.purpose == "dossier_update" else chat_titles.get(r.ref_id) if r.purpose == "chat" else None,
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

