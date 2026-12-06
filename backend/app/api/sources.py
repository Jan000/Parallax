from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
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
    await s.commit()
    await s.refresh(src)
    return _to_out(src, await _counts(s))
