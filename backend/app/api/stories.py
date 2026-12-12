from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Article, Bubble, FavoriteTopic, SavedStory, Source, Story, StoryAnalysis, StoryBubbleCoverage
from app.db.session import get_session

router = APIRouter(tags=["stories"])


class Coverage(BaseModel):
    bubble_id: int
    coverage: float
    source_count: int
    article_count: int


class StoryCard(BaseModel):
    id: int
    headline: str
    original_title: str | None
    first_seen: datetime
    last_updated: datetime
    article_count: int
    source_count: int
    bubble_count: int
    relevance: float
    blindspot_score: float
    is_top: bool
    is_saved: bool = False
    coverage: list[Coverage]
    blind_bubble_ids: list[int]
    blindspot_side: str | None = None
    has_analysis: bool
    top_entities: list[str]
    image: str | None = None


class ArticleOut(BaseModel):
    id: int
    title: str
    lead: str | None
    url: str
    source_id: int
    source_name: str
    bubble_id: int
    also_bubble_id: int | None = None  # Grenzfall: Quelle steht zusätzlich dieser Bubble nahe
    published_at: datetime | None
    is_teaser_only: bool
    image: str | None = None  # Pfad zum Vorschaubild (/media/thumb/<id>)
    media_type: str = "text"  # text | video | audio
    media_url: str | None = None
    duration_s: int | None = None
    transcript: str | None = None  # subtitles | whisper | pending | None
    in_analysis: bool = False  # floss in die aktuelle Analyse ein
    after_analysis: bool = False  # erst nach der Analyse eingegangen


class AnalysisBasis(BaseModel):
    """Datenbasis und Aktualität der Analyse."""
    articles: int  # verwendete Artikel
    sources: int  # davon verschiedene Quellen
    oldest: datetime | None  # Zeitraum der verwendeten Artikel
    newest: datetime | None
    new_articles: int  # seit der Analyse eingegangen
    new_sources: int  # davon Quellen, die in der Analyse noch nicht vertreten waren
    not_used: int  # ältere Artikel der Story, die nicht eingeflossen sind (Auswahl/zusammengeführt)
    teasers: int = 0  # davon nur als Teaser verfügbar (kein Volltext)


class AnalysisOut(BaseModel):
    id: int
    model: str
    created_at: datetime
    neutral_headline: str
    summary: str | None
    facts: list
    claims: list
    opinions: list
    framing: list
    missing_context: str | None
    thinking: str | None = None
    thinking_de: str | None = None
    verification: dict | None = None
    cited_studies: dict | None = None


class StoryDetail(StoryCard):
    summary_teaser: str | None = None
    articles: list[ArticleOut]
    analysis: AnalysisOut | None
    analysis_basis: AnalysisBasis | None = None


class StoryPage(BaseModel):
    items: list[StoryCard]
    next_cursor: str | None


async def _cards(s: AsyncSession, stories: list[Story]) -> list[StoryCard]:
    if not stories:
        return []
    ids = [st.id for st in stories]
    cov_rows = (await s.scalars(select(StoryBubbleCoverage).where(StoryBubbleCoverage.story_id.in_(ids)))).all()
    covs: dict[int, list[Coverage]] = {}
    for c in cov_rows:
        covs.setdefault(c.story_id, []).append(Coverage(bubble_id=c.bubble_id, coverage=c.coverage_score, source_count=c.source_count, article_count=c.article_count))
    side_of = dict((await s.execute(select(Bubble.id, Bubble.side))).all())
    latest = (
        select(StoryAnalysis.story_id, StoryAnalysis.neutral_headline)
        .where(StoryAnalysis.story_id.in_(ids))
        .distinct(StoryAnalysis.story_id)
        .order_by(StoryAnalysis.story_id, StoryAnalysis.version.desc())
    )
    headlines = dict((await s.execute(latest)).all())
    saved = set((await s.scalars(select(SavedStory.story_id).where(SavedStory.story_id.in_(ids)))).all())
    # Vorschaubild je Story: Artikel mit Bild, Textartikel (Pressefoto) vor Video-Thumbnails, prominente Feed-Position zuerst
    images = dict((await s.execute(text(
        """SELECT DISTINCT ON (story_id) story_id, id FROM articles
           WHERE story_id = ANY(:ids) AND thumb_path IS NOT NULL AND thumb_path <> ''
           ORDER BY story_id, (media_type <> 'text'), coalesce(feed_rank, 99), id"""
    ), {"ids": ids})).all())
    out = []
    for st in stories:
        cv = covs.get(st.id, [])
        covered = {c.bubble_id for c in cv}
        blind = [b for b, sd in side_of.items() if sd == st.blindspot_side and b not in covered] if st.blindspot_score > 0 else []
        out.append(
            StoryCard(
                id=st.id,
                headline=headlines.get(st.id) or st.title or "",
                original_title=st.title,
                first_seen=st.first_seen,
                last_updated=st.last_updated,
                article_count=st.article_count,
                source_count=st.source_count,
                bubble_count=st.bubble_count,
                relevance=st.relevance_score,
                blindspot_score=st.blindspot_score,
                is_top=st.is_top,
                coverage=sorted(cv, key=lambda c: c.bubble_id),
                blind_bubble_ids=blind,
                blindspot_side=st.blindspot_side if st.blindspot_score > 0 else None,
                has_analysis=st.id in headlines,
                is_saved=st.id in saved,
                image=f"/media/thumb/{images[st.id]}" if st.id in images else None,
                top_entities=st.top_entities[:6],
            )
        )
    return out


@router.get("/stories", response_model=StoryPage)
async def list_stories(
    filter: str = Query("all", description="all | top | blindspot | saved | favorites | favorite:<id> | bubble:<slug>"),
    min_sources: int = Query(2, ge=1),
    cursor: str | None = Query(None, description="'<iso-datetime>|<id>' aus next_cursor"),
    limit: int = Query(30, le=100),
    q: str | None = Query(None, description="Volltextsuche in Artikeltiteln/-leads"),
    s: AsyncSession = Depends(get_session),
):
    stmt = select(Story).where(Story.status == "active", Story.source_count >= min_sources)
    if filter == "top":
        stmt = stmt.where(Story.is_top)
    elif filter == "saved":
        stmt = select(Story).where(Story.id.in_(select(SavedStory.story_id)))  # gespeicherte unabhängig von Quellenzahl
    elif filter == "favorites" or filter.startswith("favorite:"):
        from app.llm.topics import prefix_tsquery

        favs = (await s.scalars(select(FavoriteTopic))).all()
        if filter.startswith("favorite:"):
            favs = [f for f in favs if str(f.id) == filter.split(":", 1)[1]]
        queries = [q for q in (prefix_tsquery(f.query) for f in favs) if q]
        if not queries:
            return StoryPage(items=[], next_cursor=None)
        tsq = " | ".join(f"({q})" for q in queries)
        stmt = stmt.where(Story.id.in_(select(Article.story_id).where(Article.tsv.op("@@")(func.to_tsquery("simple", tsq)))))
    elif filter.startswith("group:"):
        stmt = select(Story).where(Story.status == "active", Story.group_id == int(filter.split(":", 1)[1]))
    elif filter == "blindspot":
        stmt = stmt.where(Story.blindspot_score > 0)
    elif filter.startswith("bubble:"):
        bub = await s.scalar(select(Bubble.id).where(Bubble.slug == filter.split(":", 1)[1]))
        if bub is None:
            raise HTTPException(400, "unknown bubble")
        stmt = stmt.where(Story.id.in_(select(StoryBubbleCoverage.story_id).where(StoryBubbleCoverage.bubble_id == bub)))
    elif filter != "all":
        raise HTTPException(400, "unknown filter")
    if q:
        tsq = func.websearch_to_tsquery("simple", q)
        stmt = stmt.where(Story.id.in_(select(Article.story_id).where(Article.tsv.op("@@")(tsq))))
    if cursor:
        ts_s, id_s = cursor.rsplit("|", 1)
        ts = datetime.fromisoformat(ts_s)
        stmt = stmt.where(or_(Story.last_updated < ts, and_(Story.last_updated == ts, Story.id < int(id_s))))
    stmt = stmt.order_by(Story.last_updated.desc(), Story.id.desc()).limit(limit)
    stories = (await s.scalars(stmt)).all()
    nxt = f"{stories[-1].last_updated.isoformat()}|{stories[-1].id}" if len(stories) == limit else None
    return StoryPage(items=await _cards(s, list(stories)), next_cursor=nxt)


@router.get("/stories/{story_id}", response_model=StoryDetail)
async def get_story(story_id: int, s: AsyncSession = Depends(get_session)):
    st = await s.get(Story, story_id)
    if st is None:
        raise HTTPException(404)
    if st.status == "merged" and st.merged_into:
        return await get_story(st.merged_into, s)
    card = (await _cards(s, [st]))[0]
    rows = (
        await s.execute(
            select(Article, Source.name, Source.bubble_id, Source.secondary_bubble_id)
            .join(Source, Source.id == Article.source_id)
            .where(Article.story_id == story_id)
            .order_by(Article.published_at.desc().nulls_last())
        )
    ).all()
    an = await s.scalar(select(StoryAnalysis).where(StoryAnalysis.story_id == story_id).order_by(StoryAnalysis.version.desc()).limit(1))
    used = set(an.input_article_ids or []) if an else set()
    articles, basis = [], None
    for a, name, bid, sec in rows:
        after = bool(an) and a.id not in used and (a.fetched_at or a.published_at) is not None and (a.fetched_at or a.published_at) > an.created_at
        articles.append(ArticleOut(
            id=a.id, title=a.title, lead=a.lead, url=a.url_canonical, source_id=a.source_id, source_name=name, bubble_id=bid, also_bubble_id=sec,
            published_at=a.published_at, is_teaser_only=a.is_teaser_only, in_analysis=a.id in used, after_analysis=after,
            image=f"/media/thumb/{a.id}" if a.thumb_path else None, media_type=a.media_type or "text", media_url=a.media_url,
            duration_s=a.duration_s, transcript=a.transcript_source if a.transcript_state == "done" else a.transcript_state,
        ))
    if an:
        used_rows = [(a, name) for a, name, _, _ in rows if a.id in used]
        used_sources = {a.source_id for a, _ in used_rows}
        times = [a.published_at or a.fetched_at for a, _ in used_rows if (a.published_at or a.fetched_at)]
        new = [a for a, _, _, _ in rows if a.id not in used and (a.fetched_at or a.published_at) and (a.fetched_at or a.published_at) > an.created_at]
        basis = AnalysisBasis(
            articles=len(used_rows), sources=len(used_sources), oldest=min(times) if times else None, newest=max(times) if times else None,
            new_articles=len(new), new_sources=len({a.source_id for a in new} - used_sources), not_used=len(rows) - len(used_rows) - len(new),
            teasers=sum(1 for a, _ in used_rows if a.is_teaser_only),
        )
    return StoryDetail(**card.model_dump(), articles=articles, analysis=AnalysisOut.model_validate(an, from_attributes=True) if an else None,
                       analysis_basis=basis)


@router.get("/stats")
async def stats(s: AsyncSession = Depends(get_session)):
    art = dict((await s.execute(select(Article.state, func.count()).group_by(Article.state))).all())
    stories = dict((await s.execute(select(Story.status, func.count()).group_by(Story.status))).all())
    multi = await s.scalar(select(func.count()).where(Story.status == "active", Story.source_count >= 2))
    blind = await s.scalar(select(func.count()).where(Story.status == "active", Story.blindspot_score > 0))
    return {"articles": art, "stories": stories, "multi_source_stories": multi, "blindspots": blind}


def _pdf_name(title: str, prefix: str) -> str:
    import re
    import unicodedata

    slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", slug).strip("-")[:60] or prefix
    return f"Parallax-{prefix}-{slug}.pdf"


async def _bubble_dicts(s: AsyncSession) -> list[dict]:
    return [{"id": b.id, "slug": b.slug, "name": b.name, "color": b.color} for b in (await s.scalars(select(Bubble).order_by(Bubble.sort))).all()]


@router.get("/stories/{story_id}/export.pdf")
async def story_pdf(story_id: int, s: AsyncSession = Depends(get_session)):
    """Story inkl. Analyse als PDF – Inhalt wie in der App, Original-Links anklickbar."""
    from fastapi import Response

    from app.export.pdf import story_pdf as render

    detail = (await get_story(story_id, s)).model_dump()
    title = (detail.get("analysis") or {}).get("neutral_headline") or detail["headline"]
    pdf = render(detail, await _bubble_dicts(s))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_pdf_name(title, "Story")}"'})
