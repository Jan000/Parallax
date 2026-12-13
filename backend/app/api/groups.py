"""Startseite „Überblick“: Storys nach Themen gruppiert, plus Einstellungen der Gruppierung."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.stories import StoryCard, _cards
from app.cluster.grouping import CATEGORIES, grouping_status
from app.db.models import LlmSettings, Story, StoryGroup
from app.db.session import get_session

router = APIRouter(tags=["overview"])

TOP_STORIES = 5  # „Wichtigste Meldungen“ oben (einzelne Storys, damit Großereignisse nicht im Dachthema versinken)
PREVIEW_STORIES = 3
SINGLES_PER_SECTION = 30


class GroupCoverage(BaseModel):
    bubble_id: int
    coverage: float
    source_count: int
    article_count: int


class GroupCard(BaseModel):
    id: int
    label: str
    category: str
    story_count: int  # alle Storys des Dachthemas (bis 7 Tage)
    recent_count: int  # davon im gewählten Zeitraum
    source_count: int  # Quellen im gewählten Zeitraum
    relevance: float
    last_updated: datetime | None
    coverage: list[GroupCoverage]
    stories: list[StoryCard]  # relevanteste aktuelle Storys (max. 3)


class Section(BaseModel):
    title: str
    groups: list[GroupCard]
    singles: list[StoryCard]  # Einzelmeldungen (relevanteste zuerst)
    singles_total: int


class Overview(BaseModel):
    top_stories: list[StoryCard]
    sections: list[Section]
    ungrouped: list[StoryCard]  # noch nicht eingeordnete Storys mit vielen Quellen
    grouping_enabled: bool
    last_run_at: datetime | None


def _aggregate(cards: list[StoryCard]) -> list[GroupCoverage]:
    """Abdeckung je Bubble über alle Storys: höchste Abdeckung, Quellen/Artikel summiert."""
    agg: dict[int, GroupCoverage] = {}
    for card in cards:
        for c in card.coverage:
            a = agg.get(c.bubble_id)
            if a is None:
                agg[c.bubble_id] = GroupCoverage(bubble_id=c.bubble_id, coverage=c.coverage, source_count=c.source_count, article_count=c.article_count)
            else:
                a.coverage = max(a.coverage, c.coverage)
                a.source_count += c.source_count
                a.article_count += c.article_count
    return sorted(agg.values(), key=lambda c: c.bubble_id)


@router.get("/overview", response_model=Overview)
async def overview(hours: int = Query(24, ge=6, le=168), min_sources: int = Query(2, ge=1), s: AsyncSession = Depends(get_session)):
    since = datetime.now(UTC) - timedelta(hours=hours)
    recent = (
        await s.scalars(
            select(Story).where(Story.status == "active", Story.last_updated >= since, Story.source_count >= min_sources)
            .order_by(Story.relevance_score.desc())
        )
    ).all()
    gids = {st.group_id for st in recent if st.group_id}
    groups = (await s.scalars(select(StoryGroup).where(StoryGroup.id.in_(gids or {0}), StoryGroup.status == "active").order_by(StoryGroup.relevance.desc()))).all()
    by_group: dict[int, list[Story]] = {}
    singles: dict[str, list[Story]] = {}
    ungrouped: list[Story] = []
    for st in recent:
        if st.group_id:
            by_group.setdefault(st.group_id, []).append(st)
        elif st.category:
            singles.setdefault(st.category, []).append(st)
        elif st.source_count >= 3:
            ungrouped.append(st)
    top = [st for st in recent if st.is_top][:TOP_STORIES] or list(recent[:TOP_STORIES])
    totals = dict((await s.execute(
        select(Story.group_id, func.count()).where(Story.group_id.in_(gids or {0}), Story.status == "active").group_by(Story.group_id)
    )).all())

    need = {st.id: st for st in top}
    for g in groups:
        for st in by_group.get(g.id, []):
            need[st.id] = st  # alle für die Abdeckung, Vorschau nur die ersten
    for lst in singles.values():
        for st in lst[:SINGLES_PER_SECTION]:
            need[st.id] = st
    for st in ungrouped[:20]:
        need[st.id] = st
    cards = {c.id: c for c in await _cards(s, list(need.values()))}

    out_groups: dict[str, list[GroupCard]] = {}
    for g in groups:
        members = by_group.get(g.id, [])
        if not members:
            continue
        mc = [cards[st.id] for st in members]
        out_groups.setdefault(g.category, []).append(GroupCard(
            id=g.id, label=g.label, category=g.category, story_count=totals.get(g.id, len(members)), recent_count=len(members),
            source_count=g.source_count, relevance=g.relevance, last_updated=g.last_updated, coverage=_aggregate(mc), stories=mc[:PREVIEW_STORIES],
        ))
    sections = []
    for cat in CATEGORIES:
        gl, sl = out_groups.get(cat, []), singles.get(cat, [])
        if gl or sl:
            sections.append(Section(title=cat, groups=gl, singles=[cards[st.id] for st in sl[:SINGLES_PER_SECTION]], singles_total=len(sl)))
    # feste Ressort-Reihenfolge (Orientierung); Wichtiges steht ohnehin oben unter „Wichtigste Meldungen“
    cfg = await s.get(LlmSettings, 1)
    return Overview(
        top_stories=[cards[st.id] for st in top], sections=sections, ungrouped=[cards[st.id] for st in ungrouped[:20]],
        grouping_enabled=bool(cfg and cfg.grouping_enabled and cfg.enabled), last_run_at=cfg.grouping_last_run_at if cfg else None,
    )


class IndexItem(BaseModel):
    id: int
    label: str
    story_count: int
    recent_count: int  # Storys mit Aktivität in den letzten 24 h
    last_updated: datetime | None


class IndexSection(BaseModel):
    title: str
    topics: list[IndexItem]


@router.get("/groups", response_model=list[IndexSection])
async def topic_index(s: AsyncSession = Depends(get_session)):
    """Knapper Index aller aktiven Dachthemen je Ressort (aktuell wichtigste zuerst)."""
    since = datetime.now(UTC) - timedelta(hours=24)
    rows = (
        await s.execute(
            select(StoryGroup, func.count(Story.id), func.count(Story.id).filter(Story.last_updated >= since))
            .join(Story, (Story.group_id == StoryGroup.id) & (Story.status == "active"))
            .where(StoryGroup.status == "active")
            .group_by(StoryGroup.id)
            .order_by(StoryGroup.relevance.desc(), StoryGroup.last_updated.desc())
        )
    ).all()
    by_cat: dict[str, list[IndexItem]] = {}
    for g, n, recent in rows:
        by_cat.setdefault(g.category, []).append(IndexItem(id=g.id, label=g.label, story_count=n, recent_count=recent, last_updated=g.last_updated))
    return [IndexSection(title=c, topics=by_cat[c]) for c in CATEGORIES if c in by_cat]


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
    merge_threshold: float = Field(ge=0.90, le=0.97)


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
async def run_now(override_budget: bool = False):
    """Sofort einordnen (unabhängig von Zeitplan und Schalter; Tagesbudget gilt, außer mit override_budget)."""
    from app.jobs.tasks import run_grouping_job

    from procrastinate.exceptions import AlreadyEnqueued

    try:
        await run_grouping_job.defer_async(force=True, override_budget=override_budget)
    except AlreadyEnqueued:
        return {"status": "already_queued"}
    return {"status": "queued"}


# ---------- KI-Feinzuordnung (cluster/judge.py) ----------
class ClusterJudgeSettings(BaseModel):
    enabled: bool
    model: str
    daily_budget_eur: float = Field(ge=0, le=2)


async def _judge_out(s: AsyncSession, cfg: LlmSettings) -> dict:
    from app.cluster.judge import judge_status

    return {"enabled": cfg.cluster_judge_enabled, "model": cfg.cluster_judge_model,
            "daily_budget_eur": float(cfg.cluster_judge_daily_budget_eur), "status": await judge_status(s, cfg)}


@router.get("/settings/cluster-judge")
async def get_cluster_judge(s: AsyncSession = Depends(get_session)):
    return await _judge_out(s, await s.get(LlmSettings, 1))


@router.put("/settings/cluster-judge")
async def put_cluster_judge(body: ClusterJudgeSettings, s: AsyncSession = Depends(get_session)):
    from app.llm.pricing import DEFAULT_PRICES

    if body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    cfg = await s.get(LlmSettings, 1)
    cfg.cluster_judge_enabled, cfg.cluster_judge_model = body.enabled, body.model
    cfg.cluster_judge_daily_budget_eur = Decimal(str(body.daily_budget_eur))
    await s.commit()
    return await _judge_out(s, cfg)


@router.post("/cluster-judge/run", status_code=202)
async def run_cluster_judge(override_budget: bool = False):
    """Sofort prüfen (auch wenn ausgeschaltet; Tagesbudget gilt, außer mit override_budget)."""
    from procrastinate.exceptions import AlreadyEnqueued

    from app.jobs.tasks import cluster_judge

    try:
        await cluster_judge.defer_async(force=True, override_budget=override_budget)
    except AlreadyEnqueued:
        return {"status": "already_queued"}
    return {"status": "queued"}
