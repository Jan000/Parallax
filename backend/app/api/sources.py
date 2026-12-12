from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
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
    if body.secondary_bubble_id is not None:
        sec = body.secondary_bubble_id
        if sec and (sec == src.bubble_id or await s.get(Bubble, sec) is None):
            raise HTTPException(422, "Zweite Bubble muss eine andere, vorhandene Bubble sein")
        src.secondary_bubble_id = sec or None
    elif src.secondary_bubble_id == src.bubble_id:
        src.secondary_bubble_id = None  # Haupt-Bubble auf die bisherige zweite geändert
    # Abdeckung/Blindspots übernimmt der nächste rank_top-Lauf (alle 15 Minuten, bewertet die letzten 3 Tage neu)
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


# ---------------------------------------------------------------- Abo-Login je Quelle
async def _login_test(src: Source, s: AsyncSession) -> tuple[bool, str]:
    """Neuesten Artikel der Quelle mit und ohne Login abrufen und die Textlänge vergleichen."""
    import asyncio

    from app.ingest.cookies import header_for
    from app.ingest.extract import MIN_FULLTEXT, extract_text
    from app.ingest.feeds import make_client

    art = await s.scalar(select(Article).where(Article.source_id == src.id).order_by(Article.fetched_at.desc()).limit(1))
    if art is None:
        return True, "Gespeichert – noch kein Artikel zum Prüfen vorhanden"
    async with make_client() as client:
        try:
            with_login = await client.get(art.url_canonical, headers=header_for(src.id, art.url_canonical))
            without = await client.get(art.url_canonical)
        except Exception as e:  # noqa: BLE001
            return False, f"Abruf fehlgeschlagen: {type(e).__name__}"
    a = await asyncio.to_thread(extract_text, with_login.text, art.url_canonical) or ""
    b = await asyncio.to_thread(extract_text, without.text, art.url_canonical) or ""
    if len(a) >= MIN_FULLTEXT and len(a) > len(b) * 1.2:
        return True, f"Volltext mit Login: {len(a)} statt {len(b)} Zeichen"
    if len(a) >= MIN_FULLTEXT:
        return True, f"Volltext erreichbar ({len(a)} Zeichen), auch ohne Login ähnlich lang"
    return False, f"Mit Login nur {len(a)} Zeichen – Anmeldung evtl. nicht erkannt"


@router.put("/sources/{source_id}/login", response_model=SourceOut)
async def upload_login(source_id: int, request: Request, s: AsyncSession = Depends(get_session)):
    """Login-Cookies (Netscape-cookies.txt) einer Abo-Quelle speichern und sofort testen. Datei chmod 600, nie in DB/Logs."""
    from app.ingest import cookies

    src = await s.get(Source, source_id)
    if src is None:
        raise HTTPException(404)
    body = (await request.body()).decode("utf-8", "replace")
    try:
        n = cookies.save(src.id, body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    ok, msg = await _login_test(src, s)
    src.subscription_enabled = True
    src.login_at = datetime.now(UTC)
    src.login_status = ("✓ " if ok else "✗ ") + f"{msg} ({n} Cookies)"
    await s.commit()
    return _to_out(src, await _counts(s))


@router.delete("/sources/{source_id}/login", response_model=SourceOut)
async def delete_login(source_id: int, s: AsyncSession = Depends(get_session)):
    from app.ingest import cookies

    src = await s.get(Source, source_id)
    if src is None:
        raise HTTPException(404)
    cookies.delete(src.id)
    src.subscription_enabled = bool(src.credentials_ref)
    src.login_at, src.login_status = None, None
    await s.commit()
    return _to_out(src, await _counts(s))
