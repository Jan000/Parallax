from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import BubbleOut, SourceCreate, SourceOut, SourceUpdate
from app.db.models import Article, Bubble, Source
from app.db.session import get_session

router = APIRouter(tags=["sources"])


@router.get("/bubbles", response_model=list[BubbleOut])
async def list_bubbles(s: AsyncSession = Depends(get_session)):
    return (await s.scalars(select(Bubble).order_by(Bubble.sort))).all()


def _to_out(src: Source, counts: dict[int, int]) -> SourceOut:
    out = SourceOut.model_validate(src)
    out.health_status = (src.health or {}).get("status")
    out.last_error = (src.health or {}).get("last_error")
    out.article_count_24h = counts.get(src.id, 0)
    return out


async def _counts(s: AsyncSession) -> dict[int, int]:
    since = datetime.now(UTC) - timedelta(hours=24)
    rows = await s.execute(select(Article.source_id, func.count()).where(Article.fetched_at >= since).group_by(Article.source_id))
    return dict(rows.all())


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(s: AsyncSession = Depends(get_session)):
    srcs = (await s.scalars(select(Source).order_by(Source.bubble_id, Source.name))).unique().all()
    counts = await _counts(s)
    return [_to_out(x, counts) for x in srcs]


@router.post("/sources", response_model=SourceOut, status_code=201)
async def create_source(body: SourceCreate, s: AsyncSession = Depends(get_session)):
    src = Source(**body.model_dump(), active=True, health={})
    s.add(src)
    await s.commit()
    await s.refresh(src)
    return _to_out(src, {})


@router.patch("/sources/{source_id}", response_model=SourceOut)
async def update_source(source_id: int, body: SourceUpdate, s: AsyncSession = Depends(get_session)):
    src = await s.get(Source, source_id)
    if src is None:
        raise HTTPException(404)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(src, k, v)
    if body.active:
        src.suggested = False  # Vorschlag angenommen
    await s.commit()
    await s.refresh(src)
    return _to_out(src, await _counts(s))


# ---------- Quelle per URL hinzufügen ----------
class AddSource(BaseModel):
    feed_url: str
    kind: str = Field(pattern="^(rss|youtube|podcast)$")
    name: str = Field(min_length=2, max_length=128)
    url: str
    bubble_id: int
    type: str = Field("mainstream", pattern="^(public|mainstream|alternative|primary|agency)$")
    language: str | None = None
    transcribe: bool = False


@router.get("/sources/discover")
async def discover_source(url: str, s: AsyncSession = Depends(get_session)):
    """Feed zu einer URL finden (Webseite, Feed, YouTube-Kanal/-Video, Podcast) inkl. Vorschau der letzten Einträge."""
    from app.ingest.discover import DiscoveryError, discover

    try:
        res = await discover(url)
    except DiscoveryError as e:
        raise HTTPException(422, str(e)) from e
    dup = await s.scalar(select(Source).where(Source.feed_urls.any(res["feed_url"])))
    res["existing_source_id"] = dup.id if dup else None
    return res


@router.post("/sources/add", response_model=SourceOut, status_code=201)
async def add_source(body: AddSource, s: AsyncSession = Depends(get_session)):
    import re

    if await s.scalar(select(Source).where(Source.feed_urls.any(body.feed_url))):
        raise HTTPException(409, "Diese Quelle ist bereits vorhanden")
    if await s.get(Bubble, body.bubble_id) is None:
        raise HTTPException(400, "Unbekannte Bubble")
    base = re.sub(r"[^a-z0-9]+", "_", body.name.lower()).strip("_")[:40] or "quelle"
    slug, n = base, 1
    while await s.scalar(select(Source.id).where(Source.slug == slug)):
        n += 1
        slug = f"{base}_{n}"
    src = Source(
        slug=slug, name=body.name, url=body.url, feed_urls=[body.feed_url], bubble_id=body.bubble_id, type=body.type, language=body.language,
        kind=body.kind, transcribe=body.transcribe and body.kind in ("youtube", "podcast"), active=True, health={},
    )
    s.add(src)
    await s.commit()
    await s.refresh(src)
    # sofort einmal abrufen, damit die Quelle nicht erst beim nächsten Takt Artikel liefert
    from app.ingest.feeds import fetch_source, make_client

    async with make_client() as client:
        await fetch_source(client, src.id)
    await s.refresh(src)
    return _to_out(src, await _counts(s))


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(source_id: int, s: AsyncSession = Depends(get_session)):
    """Löscht die Quelle samt ihrer Artikel."""
    src = await s.get(Source, source_id)
    if src:
        await s.delete(src)
        await s.commit()
