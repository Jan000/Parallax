"""Dossiers: Verwaltung, Live-Ticker (Liste + SSE-Stream), lebende Versionen, Updates, PDF."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Article, Dossier, DossierTicker, DossierVersion, Source
from app.db.session import SessionLocal, get_session
from app.dossier.matcher import MatchSpec, find_matches, match_dossier

router = APIRouter(tags=["dossiers"])

EVERY_H = (6, 12, 24, 48, 168)


class DossierIn(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    description: str | None = None
    keywords: list[str] = []
    entities: list[str] = []
    seed_text: str | None = None
    match_threshold: float = Field(0.87, ge=0.7, le=0.99)
    active: bool = True
    auto_update: bool = True
    update_interval_h: int = 24
    update_hour: int = Field(7, ge=0, le=23)
    model: str | None = None  # "" / None = Standardmodell
    effort: Literal["", "low", "medium", "high"] | None = None
    max_articles: int = Field(40, ge=5, le=120)
    days_initial: int = Field(14, ge=1, le=90)


class MatchTest(BaseModel):
    keywords: list[str] = []
    entities: list[str] = []
    seed_text: str | None = None
    name: str | None = None
    description: str | None = None
    match_threshold: float = 0.87
    days: int = Field(7, ge=1, le=90)


def _seed_source(name: str | None, description: str | None, keywords: list[str], seed_text: str | None) -> str | None:
    """Text für die semantische Suche: eigener Seed-Text, sonst Name + Beschreibung + Stichwörter."""
    if seed_text and seed_text.strip():
        return seed_text.strip()
    parts = [p for p in (name, description, ", ".join(keywords)) if p and p.strip()]
    return ". ".join(parts) or None


async def _embed(textval: str | None) -> list[float] | None:
    if not textval:
        return None
    from app.nlp.enrich import embed_texts

    return (await asyncio.to_thread(embed_texts, [textval]))[0]


def _clean(data: dict) -> dict:
    from app.llm.pricing import DEFAULT_PRICES

    for k in ("model", "effort"):
        if data.get(k) == "":
            data[k] = None
    if data.get("model") and data["model"] not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    if "update_interval_h" in data and data["update_interval_h"] not in EVERY_H:
        raise HTTPException(422, f"Intervall muss einer von {EVERY_H} Stunden sein")
    for k in ("keywords", "entities"):
        if k in data:
            data[k] = [x.strip() for x in data[k] if x and x.strip()]
    return data


def _next_update(d: Dossier) -> datetime | None:
    from app.llm import schedule
    from app.llm.budget import TZ

    if not d.auto_update:
        return None
    now = datetime.now(UTC).astimezone(TZ)
    return schedule.next_report(now, d.update_hour, d.update_interval_h, d.last_update_at.astimezone(TZ) if d.last_update_at else None)


def _definition(d: Dossier) -> dict:
    return {
        "id": d.id, "name": d.name, "description": d.description, "keywords": d.keywords or [], "entities": d.entities or [],
        "seed_text": d.seed_text, "match_threshold": d.match_threshold, "active": d.active, "auto_update": d.auto_update,
        "update_interval_h": d.update_interval_h, "update_hour": d.update_hour, "model": d.model, "effort": d.effort,
        "max_articles": d.max_articles, "days_initial": d.days_initial, "created_at": d.created_at,
        "last_update_at": d.last_update_at, "last_update_status": d.last_update_status, "last_update_detail": d.last_update_detail,
        "next_update_at": _next_update(d), "notify": d.notify,
    }


def _version_out(v: DossierVersion) -> dict:
    return {
        "id": v.id, "version": v.version, "created_at": v.created_at, "model": v.model, "trigger": v.trigger,
        "status_summary": v.status_summary, "changes_since_last": v.changes_since_last, "confirmed_facts": v.confirmed_facts,
        "contested_narratives": v.contested_narratives, "timeline": v.timeline, "open_questions": v.open_questions,
        "new_article_count": v.new_article_count, "cost_eur": float(v.cost_eur) if v.cost_eur is not None else None,
        "thinking": v.thinking,
    }


async def _articles_for(s: AsyncSession, v: DossierVersion) -> list[dict]:
    ids: set[int] = set(v.input_article_ids or [])
    for key in ("changes_since_last", "confirmed_facts", "contested_narratives", "timeline"):
        for item in getattr(v, key) or []:
            ids.update(item.get("article_ids", []))
    rows = (
        await s.execute(
            select(Article.id, Article.title, Article.url_canonical, Article.published_at, Article.story_id, Source.name, Source.bubble_id)
            .join(Source, Source.id == Article.source_id)
            .where(Article.id.in_(ids or {0}))
            .order_by(Article.published_at)
        )
    ).all()
    return [
        {"id": r.id, "title": r.title, "url": r.url_canonical, "published_at": r.published_at, "story_id": r.story_id, "source_name": r.name, "bubble_id": r.bubble_id}
        for r in rows
    ]


async def _counts(s: AsyncSession, dossier_id: int) -> tuple[int, int]:
    since = datetime.now(UTC) - timedelta(hours=24)
    row = (
        await s.execute(
            select(func.count(), func.count().filter(DossierTicker.matched_at >= since)).where(DossierTicker.dossier_id == dossier_id)
        )
    ).one()
    return int(row[0]), int(row[1])


# ---------- Verwaltung ----------
@router.get("/dossiers")
async def list_dossiers(s: AsyncSession = Depends(get_session)):
    out = []
    for d in (await s.scalars(select(Dossier).order_by(Dossier.created_at.desc()))).all():
        total, day = await _counts(s, d.id)
        v = await s.scalar(select(DossierVersion).where(DossierVersion.dossier_id == d.id).order_by(DossierVersion.version.desc()).limit(1))
        out.append({
            **_definition(d), "ticker_total": total, "ticker_24h": day,
            "latest_version": v.version if v else None, "latest_at": v.created_at if v else None,
            "latest_summary": (v.status_summary[:280] if v else None),
        })
    return out


@router.post("/dossiers/test-match")
async def test_match(body: MatchTest, s: AsyncSession = Depends(get_session)):
    """Vorschau der Treffer (kostenlos): wie viele Artikel der letzten Tage würden in den Ticker kommen und warum."""
    seed = await _embed(_seed_source(body.name, body.description, body.keywords, body.seed_text))
    hits = await find_matches(s, MatchSpec(body.keywords, body.entities, seed, body.match_threshold), datetime.now(UTC) - timedelta(days=body.days))
    by_reason: dict[str, int] = {}
    for h in hits:
        for r in h["reason"].split("+"):
            by_reason[r] = by_reason.get(r, 0) + 1
    # nur semantisch gefundene Treffer knapp über der Schwelle zeigen, wie „scharf“ die Schwelle ist
    return {"total": len(hits), "by_reason": by_reason, "sample": hits[:20],
            "semantic_only": [h for h in hits if h["reason"] == "Ähnlichkeit"][:10]}


@router.post("/dossiers", status_code=201)
async def create_dossier(body: DossierIn, s: AsyncSession = Depends(get_session)):
    data = _clean(body.model_dump())
    d = Dossier(**data)
    d.seed_embedding = await _embed(_seed_source(d.name, d.description, d.keywords, d.seed_text))
    s.add(d)
    await s.flush()
    # Rückblick: Treffer der letzten Tage sofort in den Ticker (ohne „live“ aufzupoppen)
    await match_dossier(s, d, datetime.now(UTC) - timedelta(days=d.days_initial), backfill=True)
    await s.commit()
    total, day = await _counts(s, d.id)
    return {**_definition(d), "ticker_total": total, "ticker_24h": day}


@router.patch("/dossiers/{dossier_id}")
async def update_definition(dossier_id: int, body: DossierIn, s: AsyncSession = Depends(get_session)):
    d = await s.get(Dossier, dossier_id)
    if d is None:
        raise HTTPException(404)
    data = _clean(body.model_dump())
    match_keys = ("keywords", "entities", "seed_text", "match_threshold", "name", "description")
    rematch = any(data[k] != getattr(d, k) for k in match_keys)
    for k, v in data.items():
        setattr(d, k, v)
    if rematch:
        # Trefferdefinition geändert → Ticker im Rückblick-Zeitraum neu aufbauen
        d.seed_embedding = await _embed(_seed_source(d.name, d.description, d.keywords, d.seed_text))
        await s.execute(delete(DossierTicker).where(DossierTicker.dossier_id == d.id))
        await s.flush()
        await match_dossier(s, d, datetime.now(UTC) - timedelta(days=d.days_initial), backfill=True)
    await s.commit()
    total, day = await _counts(s, d.id)
    return {**_definition(d), "ticker_total": total, "ticker_24h": day, "rematched": rematch}


@router.delete("/dossiers/{dossier_id}", status_code=204)
async def delete_dossier(dossier_id: int, s: AsyncSession = Depends(get_session)):
    d = await s.get(Dossier, dossier_id)
    if d:
        await s.delete(d)
        await s.commit()


@router.get("/dossiers/{dossier_id}")
async def get_dossier(dossier_id: int, version: int | None = None, s: AsyncSession = Depends(get_session)):
    d = await s.get(Dossier, dossier_id)
    if d is None:
        raise HTTPException(404)
    q = select(DossierVersion).where(DossierVersion.dossier_id == d.id)
    v = await s.scalar((q.where(DossierVersion.version == version) if version else q.order_by(DossierVersion.version.desc())).limit(1))
    versions = (
        await s.execute(
            select(DossierVersion.version, DossierVersion.created_at, DossierVersion.new_article_count, DossierVersion.model,
                   DossierVersion.cost_eur, DossierVersion.trigger)
            .where(DossierVersion.dossier_id == d.id).order_by(DossierVersion.version.desc())
        )
    ).all()
    total, day = await _counts(s, d.id)
    new_since = await s.scalar(
        select(func.count()).where(DossierTicker.dossier_id == d.id, DossierTicker.matched_at > v.created_at)
    ) if v else total
    return {
        **_definition(d), "ticker_total": total, "ticker_24h": day, "new_since_current": new_since or 0,
        "current": _version_out(v) if v else None,
        "articles": await _articles_for(s, v) if v else [],
        "versions": [
            {"version": r.version, "created_at": r.created_at, "new_article_count": r.new_article_count, "model": r.model,
             "cost_eur": float(r.cost_eur) if r.cost_eur is not None else None, "trigger": r.trigger}
            for r in versions
        ],
    }


# ---------- Ticker ----------
def _iso(o):
    return o.isoformat() if isinstance(o, datetime) else str(o)


_TICKER_SQL = """
SELECT t.dossier_id, d.name AS dossier_name, a.id AS article_id, a.title, a.lead, a.url_canonical AS url, s.name AS source_name,
       s.bubble_id, a.published_at, t.matched_at, t.match_reason AS reason, t.match_score AS score, a.story_id
FROM dossier_ticker t JOIN dossiers d ON d.id = t.dossier_id JOIN articles a ON a.id = t.article_id JOIN sources s ON s.id = a.source_id
"""


def _ticker_item(r) -> dict:
    return {
        "dossier_id": r.dossier_id, "dossier_name": r.dossier_name, "article_id": r.article_id, "title": r.title,
        "lead": (r.lead or "")[:300] or None, "url": r.url, "source_name": r.source_name, "bubble_id": r.bubble_id,
        "published_at": r.published_at, "matched_at": r.matched_at, "reason": r.reason, "score": r.score, "story_id": r.story_id,
    }


@router.get("/dossiers/{dossier_id}/ticker")
async def ticker(dossier_id: int, before: datetime | None = None, limit: int = Query(50, le=200), s: AsyncSession = Depends(get_session)):
    """Ticker, neueste zuerst (sortiert nach Veröffentlichung)."""
    sql = _TICKER_SQL + " WHERE t.dossier_id = :d" + (" AND coalesce(a.published_at, a.fetched_at) < :before" if before else "")
    sql += " ORDER BY coalesce(a.published_at, a.fetched_at) DESC LIMIT :n"
    rows = (await s.execute(text(sql), {"d": dossier_id, "before": before, "n": limit})).all()
    items = [_ticker_item(r) for r in rows]
    return {"items": items, "next_before": (items[-1]["published_at"] if len(items) == limit else None)}


@router.get("/stream/ticker")
async def stream_ticker(request: Request, dossier_id: int | None = None):
    """Server-Sent Events: neue Ticker-Einträge (ein Dossier oder alle aktiven), Prüfung alle 3 s, Keep-alive alle 15 s."""
    from sse_starlette.sse import EventSourceResponse

    async def events():
        cursor = datetime.now(UTC)
        while not await request.is_disconnected():
            async with SessionLocal() as s:
                sql = _TICKER_SQL + " WHERE t.matched_at > :c" + (" AND t.dossier_id = :d" if dossier_id else "") + " ORDER BY t.matched_at"
                rows = (await s.execute(text(sql), {"c": cursor, "d": dossier_id})).all()
            for r in rows:
                cursor = max(cursor, r.matched_at)
                yield {"event": "ticker", "data": json.dumps(_ticker_item(r), default=_iso, ensure_ascii=False)}
            await asyncio.sleep(3)

    return EventSourceResponse(events(), ping=15)


# ---------- Updates ----------
class UpdateRequest(BaseModel):
    model: str | None = None
    override_budget: bool = False


@router.get("/dossiers/{dossier_id}/update/preview")
async def update_preview(dossier_id: int):
    from app.dossier.update import preview

    p = await preview(dossier_id)
    if p is None:
        raise HTTPException(404)
    return p


@router.post("/dossiers/{dossier_id}/update", status_code=202)
async def start_update(dossier_id: int, body: UpdateRequest, s: AsyncSession = Depends(get_session)):
    from app.jobs.tasks import run_dossier_update
    from app.llm.client import api_key_configured
    from app.llm.pricing import DEFAULT_PRICES

    d = await s.get(Dossier, dossier_id)
    if d is None:
        raise HTTPException(404)
    if not api_key_configured():
        raise HTTPException(409, "Auf dem Server ist kein ANTHROPIC_API_KEY gesetzt")
    if body.model and body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    d.last_update_status, d.last_update_detail = "running", None
    await s.commit()
    await run_dossier_update.defer_async(dossier_id=d.id, trigger="manual", model=body.model or None, override_budget=body.override_budget)
    return {"status": "queued"}


@router.get("/dossiers/{dossier_id}/export.pdf")
async def dossier_pdf(dossier_id: int, version: int | None = None, s: AsyncSession = Depends(get_session)):
    from app.api.stories import _bubble_dicts, _pdf_name
    from app.export.pdf import dossier_pdf as render

    data = await get_dossier(dossier_id, version, s)
    if not data["current"]:
        raise HTTPException(409, "Dossier hat noch keinen Stand")
    pdf = render(data, await _bubble_dicts(s))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_pdf_name(data["name"], "Dossier")}"'})


class NotifyIn(BaseModel):
    notify: bool


@router.put("/dossiers/{dossier_id}/notify")
async def set_notify(dossier_id: int, body: NotifyIn, s: AsyncSession = Depends(get_session)):
    """Handy-Benachrichtigung bei neuem Dossier-Stand an/aus."""
    d = await s.get(Dossier, dossier_id)
    if d is None:
        raise HTTPException(404)
    d.notify = body.notify
    await s.commit()
    return {"notify": d.notify}
