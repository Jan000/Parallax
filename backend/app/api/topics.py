from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Article, Source, TopicAnalysis
from app.db.session import get_session
from app.llm import topics
from app.llm.pricing import DEFAULT_PRICES

router = APIRouter(tags=["topics"])

DepthKey = Literal["kompakt", "standard", "gruendlich", "maximal"]


class TopicRequest(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    days: int = Field(7, ge=1, le=365)
    depth: DepthKey = "standard"


class TopicCreate(TopicRequest):
    model: str
    override_budget: bool = Field(False, description="Tages-/Monatsbudget bewusst überschreiten (Guthaben wird trotzdem geprüft)")


def _check_model(m: str) -> None:
    if m not in DEFAULT_PRICES:
        raise HTTPException(400, f"Unbekanntes Modell: {m}")


@router.get("/topics/depths")
async def depths():
    return [
        {"key": k, "label": d.label, "description": d.description, "max_articles": d.max_articles, "effort": d.effort}
        for k, d in topics.DEPTHS.items()
    ]


@router.get("/topics/suggestions")
async def suggestions(s: AsyncSession = Depends(get_session)):
    from app.db.models import FavoriteTopic

    favs = (await s.scalars(select(FavoriteTopic).order_by(FavoriteTopic.created_at.desc()))).all()
    fav = [{"kind": "favorit", "label": f.label or f.query, "query": f.query, "days": f.days, "sources": 0} for f in favs]
    seen = {f.query.lower() for f in favs}
    return fav + [x for x in await topics.suggestions() if x["query"].lower() not in seen]


@router.post("/topics/preview")
async def preview(body: TopicRequest):
    return await topics.preview(body.query.strip(), body.days, body.depth)


@router.post("/topics", status_code=202)
async def create(body: TopicCreate):
    _check_model(body.model)
    p = await topics.preview(body.query.strip(), body.days, body.depth)
    if not p["api_key_configured"]:
        raise HTTPException(409, "Auf dem Server ist kein ANTHROPIC_API_KEY gesetzt")
    if p["selected_articles"] == 0:
        raise HTTPException(422, "Keine passenden Artikel im Zeitraum gefunden")
    q = next(x for x in p["quotes"] if x["model"] == body.model)
    if not q["credit_ok"]:
        raise HTTPException(402, "Anthropic-Guthaben reicht für diese Analyse nicht (Obergrenze)")
    if not q["within_budget"] and not body.override_budget:
        raise HTTPException(409, "Analyse übersteigt das Restbudget – mit override_budget bestätigen")
    ta = await topics.create(body.query.strip(), body.days, body.depth, body.model, body.override_budget)
    from app.jobs.tasks import run_topic_analysis

    await run_topic_analysis.defer_async(topic_id=ta.id)
    return {"id": ta.id, "status": ta.status, "est_cost_eur": q["expected_eur"]}


class TopicSummary(BaseModel):
    id: int
    query: str
    days: int
    depth: str
    model: str
    status: str
    title: str | None
    cost_eur: float | None
    est_cost_eur: float | None
    created_at: datetime
    finished_at: datetime | None
    error: str | None


def _summary(t: TopicAnalysis) -> TopicSummary:
    return TopicSummary(
        id=t.id, query=t.query, days=t.days, depth=t.depth, model=t.model, status=t.status,
        title=(t.result or {}).get("title"), cost_eur=float(t.cost_eur) if t.cost_eur is not None else None,
        est_cost_eur=float(t.est_cost_eur) if t.est_cost_eur is not None else None,
        created_at=t.created_at, finished_at=t.finished_at, error=t.error,
    )


@router.get("/topics", response_model=list[TopicSummary])
async def list_topics(s: AsyncSession = Depends(get_session)):
    return [_summary(t) for t in (await s.scalars(select(TopicAnalysis).order_by(TopicAnalysis.created_at.desc()).limit(50))).all()]


async def _freshness(s: AsyncSession, t: TopicAnalysis, used_rows) -> dict | None:
    """Datenbasis und Aktualität: seit der Analyse eingegangene passende Artikel, neuere Analyse zum selben Thema."""
    if t.status not in ("done", "error") or not t.result:
        return None
    from app.llm.topics import find_articles

    done_at = t.finished_at or t.created_at
    used_ids = set(t.article_ids or [])
    used_sources = {r.name for r in used_rows}
    found = await find_articles(s, t.query, t.days)
    new = [f for f in found if f[0].id not in used_ids and (f[0].fetched_at or f[0].published_at) and (f[0].fetched_at or f[0].published_at) > done_at]
    times = [r.published_at for r in used_rows if r.published_at]
    newer = await s.scalar(
        select(TopicAnalysis.id).where(
            func.lower(TopicAnalysis.query) == t.query.lower(), TopicAnalysis.status == "done", TopicAnalysis.created_at > t.created_at
        ).order_by(TopicAnalysis.created_at.desc()).limit(1)
    )
    return {
        "analyzed_at": done_at, "articles": len(used_rows), "sources": len(used_sources),
        "oldest": min(times) if times else None, "newest": max(times) if times else None,
        "new_articles": len(new), "new_sources": len({f[1] for f in new} - used_sources), "newer_analysis_id": newer,
        "teasers": sum(1 for r in used_rows if r.is_teaser_only),  # davon nur Teaser (kein Volltext)
    }


@router.get("/topics/{topic_id}")
async def get_topic(topic_id: int, s: AsyncSession = Depends(get_session)):
    t = await s.get(TopicAnalysis, topic_id)
    if t is None:
        raise HTTPException(404)
    rows = (
        await s.execute(
            select(Article.id, Article.title, Article.url_canonical, Article.published_at, Source.name, Source.bubble_id, Article.is_teaser_only)
            .join(Source, Source.id == Article.source_id)
            .where(Article.id.in_(t.article_ids or [0]))
            .order_by(Article.published_at)
        )
    ).all()
    return {
        **_summary(t).model_dump(),
        "freshness": await _freshness(s, t, rows),
        "stats": t.stats,
        "result": t.result,
        "verification": t.verification,
        "thinking": t.thinking,
        "thinking_de": t.thinking_de,
        "articles": [
            {"id": r.id, "title": r.title, "url": r.url_canonical, "published_at": r.published_at, "source_name": r.name, "bubble_id": r.bubble_id}
            for r in rows
        ],
    }


@router.get("/topics/{topic_id}/export.pdf")
async def topic_pdf(topic_id: int, s: AsyncSession = Depends(get_session)):
    """Themen-Analyse als PDF – Inhalt wie in der App, Original-Links anklickbar."""
    from fastapi import Response

    from app.api.stories import _bubble_dicts, _pdf_name
    from app.export.pdf import topic_pdf as render

    t = await get_topic(topic_id, s)
    if not t.get("result"):
        raise HTTPException(409, "Analyse ist noch nicht fertig")
    pdf = render(t, await _bubble_dicts(s))
    title = t["result"].get("title") or t["query"]
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_pdf_name(title, "Thema")}"'})
