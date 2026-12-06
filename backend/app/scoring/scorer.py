"""Bubble-Abdeckung, Relevanz, Blindspots, Top-Storys – rein lokal, ohne LLM.

Definitionen:
- coverage(b)  = min(1, berichtende_Quellen(b) / (FULL_SHARE · aktive_Quellen(b)))
- breadth      = Anteil der "Medien-Bubbles" mit coverage > 0
- relevance    = log2(1 + Quellen) · (0.4 + 0.6 · breadth) · 0.5^(Alter_h / HALF_LIFE_H)
- blindspot    = (Ø coverage der berichtenden Bubbles) · (Anteil Bubbles ohne Abdeckung),
                 nur wenn ≥ MIN_SOURCES_BLINDSPOT Quellen aus ≥ 2 Bubbles berichten
Primärquellen zählen zur Abdeckung, aber nicht als "blinde" Bubble.
"""

import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update

from app.db.models import Article, Bubble, Source, Story, StoryBubbleCoverage
from app.db.session import SessionLocal

FULL_SHARE = 0.4
HALF_LIFE_H = 18.0
MIN_SOURCES_BLINDSPOT = 4
BLINDSPOT_EXEMPT = {"primaerquelle"}
TOP_N = 40
TOP_MIN_SOURCES = 3


def bubble_coverage(reporting: dict[int, set[int]], active: dict[int, int]) -> dict[int, float]:
    return {b: min(1.0, len(reporting.get(b, ())) / max(1.0, FULL_SHARE * n)) for b, n in active.items() if n > 0}


def relevance(source_count: int, breadth: float, age_h: float) -> float:
    return math.log2(1 + source_count) * (0.4 + 0.6 * breadth) * 0.5 ** (max(0.0, age_h) / HALF_LIFE_H)


def blindspot(cov: dict[int, float], eligible: set[int], source_count: int) -> float:
    elig = {b: c for b, c in cov.items() if b in eligible}
    covering = [c for c in elig.values() if c > 0]
    if source_count < MIN_SOURCES_BLINDSPOT or len(covering) < 2 or not elig:
        return 0.0
    blind_share = sum(1 for c in elig.values() if c == 0) / len(elig)
    return round((sum(covering) / len(covering)) * blind_share, 4)


async def score_stories(story_ids: set[int] | None = None) -> int:
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        bubbles = (await s.scalars(select(Bubble))).all()
        eligible = {b.id for b in bubbles if b.slug not in BLINDSPOT_EXEMPT}
        active = dict((await s.execute(select(Source.bubble_id, func.count()).where(Source.active).group_by(Source.bubble_id))).all())

        q = select(Story.id).where(Story.status == "active")
        if story_ids:
            q = q.where(Story.id.in_(story_ids))
        else:
            q = q.where(Story.last_updated >= now - timedelta(days=3))
        ids = (await s.scalars(q)).all()

        for sid in ids:
            rows = (
                await s.execute(
                    select(Source.bubble_id, Article.source_id, func.count()).join(Source, Source.id == Article.source_id).where(Article.story_id == sid).group_by(Source.bubble_id, Article.source_id)
                )
            ).all()
            reporting: dict[int, set[int]] = defaultdict(set)
            arts_per_bubble: dict[int, int] = defaultdict(int)
            for bid, src_id, n in rows:
                reporting[bid].add(src_id)
                arts_per_bubble[bid] += n
            cov = bubble_coverage(reporting, active)
            st = await s.get(Story, sid)
            src_count = sum(len(v) for v in reporting.values())
            elig_cov = [c for b, c in cov.items() if b in eligible]
            breadth = sum(1 for c in elig_cov if c > 0) / max(1, len(elig_cov))
            age_h = (now - st.last_updated).total_seconds() / 3600
            st.source_count = src_count
            st.bubble_count = len(reporting)
            st.relevance_score = round(relevance(src_count, breadth, age_h), 4)
            st.blindspot_score = blindspot(cov, eligible, src_count)

            await s.execute(delete(StoryBubbleCoverage).where(StoryBubbleCoverage.story_id == sid))
            s.add_all(
                StoryBubbleCoverage(story_id=sid, bubble_id=b, article_count=arts_per_bubble.get(b, 0), source_count=len(reporting.get(b, ())), coverage_score=round(c, 4))
                for b, c in cov.items()
                if c > 0
            )
        await s.commit()
    return len(ids)


async def rank_top_stories() -> int:
    """Relevanz altert mit der Zeit → regelmäßig neu berechnen und Top-N markieren."""
    await score_stories()
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        await s.execute(update(Story).where(Story.is_top).values(is_top=False))
        top = (
            await s.scalars(
                select(Story.id)
                .where(Story.status == "active", Story.last_updated >= now - timedelta(hours=36), Story.source_count >= TOP_MIN_SOURCES)
                .order_by(Story.relevance_score.desc())
                .limit(TOP_N)
            )
        ).all()
        if top:
            await s.execute(update(Story).where(Story.id.in_(top)).values(is_top=True))
        await s.commit()
    return len(top)
