"""Volltext-Extraktion mit Paywall-Fallback auf den Feed-Teaser."""

import asyncio
import logging
import os
from collections import defaultdict
from urllib.parse import urlsplit

import httpx
import trafilatura
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Article, Source
from app.db.session import SessionLocal
from app.ingest.feeds import make_client

log = logging.getLogger(__name__)

MAX_BODY = 20_000
MIN_FULLTEXT = 600  # darunter gilt der Text als Teaser/Paywall-Stub


def _credentials_headers(src: Source, url: str = "") -> dict:
    """Abo-Quellen: Login-Cookies (per Handy übertragen) oder Cookie-Header aus .env (PARALLAX_CRED_<REF>), nur wenn aktiviert."""
    if src.subscription_enabled and url:
        from app.ingest.cookies import header_for

        h = header_for(src.id, url)
        if h:
            return h
    if src.subscription_enabled and src.credentials_ref:
        raw = os.environ.get(f"PARALLAX_CRED_{src.credentials_ref.upper()}")
        if raw and ":" in raw:
            k, v = raw.split(":", 1)
            return {k.strip(): v.strip()}
    return {}


def should_fetch_fulltext(src: Source) -> bool:
    if not get_settings().extract_fulltext:
        return False
    return src.paywall != "hard" or src.subscription_enabled


def extract_text(html: str, url: str) -> str | None:
    txt = trafilatura.extract(html, url=url, include_comments=False, include_tables=False, favor_precision=True, deduplicate=True)
    return txt[:MAX_BODY] if txt else None


def page_image(html: str) -> str | None:
    """Aufmacherbild der Seite (og:image / twitter:image)."""
    import re

    m = re.search(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]*content=["\']([^"\']+)', html, re.I) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image|twitter:image)["\']', html, re.I
    )
    url = m.group(1).strip() if m else None
    return url if url and url.startswith("http") else None


async def _extract_one(client: httpx.AsyncClient, art: Article, host_sem: asyncio.Semaphore) -> None:
    src = art.source
    if not should_fetch_fulltext(src):
        art.state = "extracted"
        return
    try:
        async with host_sem:
            r = await client.get(art.url_canonical, headers=_credentials_headers(src, art.url_canonical))
        r.raise_for_status()
        body = await asyncio.to_thread(extract_text, r.text, art.url_canonical)
        if not art.image_url:
            art.image_url = await asyncio.to_thread(page_image, r.text)
    except Exception as exc:  # noqa: BLE001
        log.debug("extract failed %s: %s", art.url_canonical, exc)
        body = None
    if body and len(body) >= MIN_FULLTEXT and len(body) > 1.5 * len(art.lead or ""):
        art.body_text = body
        art.is_teaser_only = False
    art.state = "extracted"


async def extract_pending(batch: int = 80) -> int:
    async with SessionLocal() as s:
        arts = (
            await s.scalars(select(Article).where(Article.state == "new").order_by(Article.id).limit(batch).with_for_update(skip_locked=True, of=Article))
        ).unique().all()
        if not arts:
            return 0
        host_sems: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(2))  # höflich: max 2 parallel je Host
        global_sem = asyncio.Semaphore(get_settings().fetch_concurrency * 2)

        async with make_client() as client:

            async def run(a: Article) -> None:
                async with global_sem:
                    await _extract_one(client, a, host_sems[urlsplit(a.url_canonical).netloc])

            await asyncio.gather(*(run(a) for a in arts))
        await s.commit()
        return len(arts)
