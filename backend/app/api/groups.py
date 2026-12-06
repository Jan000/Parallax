"""Startseite „Überblick“: Storys nach Themen gruppiert, plus Einstellungen der Gruppierung."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.stories import StoryCard, _cards
from app.cluster.grouping import CATEGORIES, grouping_status
from app.db.models import LlmSettings, Story, StoryGroup
from app.db.session import get_session

router = APIRouter(tags=["overview"])

TOP_GROUPS = 6  # „Wichtigste Themen“ oben
PREVIEW_STORIES = 3


class GroupCoverage(BaseModel):
    bubble_id: int
    coverage: float
    source_count: int
    article_count: int


class GroupCard(BaseModel):
    id: int
    label: str
    category: str
    story_count: int
    source_count: int
    relevance: float
    last_updated: datetime | None
    coverage: list[GroupCoverage]
    stories: list[StoryCard]  # die wichtigsten (max. 3)


class Section(BaseModel):
    title: str
    groups: list[GroupCard]


class Overview(BaseModel):
    sections: list[Section]
    ungrouped: list[StoryCard]  # noch nicht eingeordnete Storys mit vielen Quellen
    grouping_enabled: bool
    last_run_at: datetime | None


@router.get("/overview", response_model=Overview)
async def overview(hours: int = Query(24, ge=6, le=168), min_sources: int = Query(2, ge=1), s: AsyncSession = Depends(get_session)):
    since = datetime.now(UTC) - timedelta(hours=hours)
    groups = (
        await s.scalars(select(StoryGroup).where(StoryGroup.status == "active", StoryGroup.last_updated >= since).order_by(StoryGroup.relevance.desc()))
    ).all()
    gids = [g.id for g in groups]
    stories = (
        await s.scalars(
            select(Story).where(Story.group_id.in_(gids or [0]), Story.status == "active", Story.source_count >= min_sources)
            .order_by(Story.relevance_score.desc())
        )
    ).all()
    by_group: dict[int, list[Story]] = {}
    for st in stories:
        by_group.setdefault(st.group_id, []).append(st)
    preview = [st for g in groups for st in by_group.get(g.id, [])]
    cards = {c.id: c for c in await _cards(s, preview)}

    out_groups: list[GroupCard] = []
    for g in groups:
        members = by_group.get(g.id, [])
        if not members:
            continue
        # Abdeckung je Bubble über alle Storys des Themas: höchste Abdeckung, Quellen/Artikel summiert
        agg: dict[int, GroupCoverage] = {}
        for st in members:
            for c in cards[st.id].coverage:
                a = agg.get(c.bubble_id)
                if a is None:
                    agg[c.bubble_id] = GroupCoverage(bubble_id=c.bubble_id, coverage=c.coverage, source_count=c.source_count, article_count=c.article_count)
                else:
                    a.coverage = max(a.coverage, c.coverage)
                    a.source_count += c.source_count
                    a.article_count += c.article_count
        out_groups.append(GroupCard(
            id=g.id, label=g.label, category=g.category, story_count=len(members), source_count=g.source_count, relevance=g.relevance,
            last_updated=g.last_updated, coverage=sorted(agg.values(), key=lambda c: c.bubble_id),
            stories=[cards[st.id] for st in members[:PREVIEW_STORIES]],
        ))
    top = out_groups[:TOP_GROUPS]
    top_ids = {g.id for g in top}
    sections = [Section(title="Wichtigste Themen", groups=top)] if top else []
    for cat in CATEGORIES:
        lst = [g for g in out_groups if g.category == cat and g.id not in top_ids]
        if lst:
            sections.append(Section(title=cat, groups=lst))

    ungrouped = (
        await s.scalars(
            select(Story).where(Story.status == "active", Story.group_id.is_(None), Story.source_count >= max(3, min_sources), Story.last_updated >= since)
            .order_by(Story.relevance_score.desc()).limit(20)
        )
    ).all()
    cfg = await s.get(LlmSettings, 1)
    return Overview(sections=sections, ungrouped=await _cards(s, list(ungrouped)),
                    grouping_enabled=bool(cfg and cfg.grouping_enabled and cfg.enabled), last_run_at=cfg.grouping_last_run_at if cfg else None)


@router.get("/groups/{group_id}")
async def get_group(group_id: int, s: AsyncSession = Depends(get_session)):
    g = await s.get(StoryGroup, group_id)
    if g is None:
        raise HTTPException(404)
    stories = (await s.scalars(select(Story).where(Story.group_id == g.id, Story.status == "active").order_by(Story.last_updated.desc()))).all()
    return {"id": g.id, "label": g.label, "category": g.category, "story_count": g.story_count, "source_count": g.source_count,
            "last_updated": g.last_updated, "stories": await _cards(s, list(stories))}


# ---------- Einstellungen ----------
class GroupingSettings(BaseModel):
    enabled: bool
    model: str
    from_hour: int = Field(ge=0, le=23)
    to_hour: int = Field(ge=1, le=24)
    interval_min: int
    max_stories: int = Field(ge=20, le=300)
    min_sources: int = Field(ge=1, le=6)
    daily_budget_eur: float = Field(ge=0, le=5)
    merge: bool
    merge_threshold: float = Field(ge=0.85, le=0.95)


FIELDS = ("enabled", "model", "from_hour", "to_hour", "interval_min", "max_stories", "min_sources", "daily_budget_eur", "merge", "merge_threshold")


def _settings(cfg: LlmSettings) -> dict:
    d = {f: getattr(cfg, f"grouping_{f}") for f in FIELDS}
    d["daily_budget_eur"] = float(d["daily_budget_eur"])
    return d


@router.get("/settings/grouping")
async def get_grouping(s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    return {**_settings(cfg), "status": await grouping_status(s, cfg)}


@router.put("/settings/grouping")
async def put_grouping(body: GroupingSettings, s: AsyncSession = Depends(get_session)):
    from app.llm.pricing import DEFAULT_PRICES
    from app.llm.schedule import INTERVALS

    if body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    if body.interval_min not in INTERVALS:
        raise HTTPException(422, f"Takt muss einer von {INTERVALS} Minuten sein")
    if body.from_hour >= body.to_hour:
        raise HTTPException(422, "„Von“ muss vor „Bis“ liegen")
    cfg = await s.get(LlmSettings, 1)
    for f in FIELDS:
        v = getattr(body, f)
        setattr(cfg, f"grouping_{f}", Decimal(str(v)) if f == "daily_budget_eur" else v)
    await s.commit()
    return {**_settings(cfg), "status": await grouping_status(s, cfg)}


@router.post("/grouping/run", status_code=202)
async def run_now():
    """Sofort einordnen (unabhängig von Zeitplan und Schalter; Tagesbudget gilt)."""
    from app.jobs.tasks import run_grouping_job

    from procrastinate.exceptions import AlreadyEnqueued

    try:
        await run_grouping_job.defer_async(force=True)
    except AlreadyEnqueued:
        return {"status": "already_queued"}
    return {"status": "queued"}
