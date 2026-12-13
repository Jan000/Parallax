"""Volltext-Extraktion mit Paywall-Fallback auf den Feed-Teaser."""

import asyncio
import json
import logging
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import trafilatura
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Article, Source
from app.db.session import SessionLocal
from app.ingest.boilerplate import clean_body, is_consent_page, learn, learned_hashes
from app.ingest.feeds import _curl_get, _impersonate_get, make_client, source_headers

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


_LDJSON = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
_ARTICLE_TYPES = {"newsarticle", "article", "reportagenewsarticle", "analysisnewsarticle", "blogposting", "liveblogposting", "opinionnewsarticle"}


def jsonld_body(html: str) -> str | None:
    """articleBody aus strukturierten Daten (schema.org) – nur für frei zugängliche Artikel.
    Artikel mit isAccessibleForFree = false werden nicht genutzt (das wäre Paywall-Umgehung)."""
    best = None
    for raw in _LDJSON.findall(html):
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            o = stack.pop()
            if isinstance(o, list):
                stack.extend(o)
                continue
            if not isinstance(o, dict):
                continue
            stack.extend(o.get("@graph") or [])
            typ = o.get("@type")
            types = {t.lower() for t in (typ if isinstance(typ, list) else [typ]) if isinstance(t, str)}
            if not types & _ARTICLE_TYPES:
                continue
            if str(o.get("isAccessibleForFree", "true")).lower() in ("false", "0"):
                return None
            body = o.get("articleBody")
            if isinstance(body, str) and (best is None or len(body) > len(best)):
                best = body
    if not best:
        return None
    from app.ingest.feeds import html_text

    return html_text(best, MAX_BODY) if "<" in best else best.strip()[:MAX_BODY]


def page_image(html: str) -> str | None:
    """Aufmacherbild der Seite (og:image / twitter:image)."""
    m = re.search(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]*content=["\']([^"\']+)', html, re.I) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image|twitter:image)["\']', html, re.I
    )
    url = m.group(1).strip() if m else None
    return url if url and url.startswith("http") else None


@dataclass
class Fetched:
    raw: str | None  # Rohtext (vor Bereinigung)
    status: str  # vorläufiger Abrufstatus


async def _fetch_one(client: httpx.AsyncClient, art: Article, host_sem: asyncio.Semaphore) -> Fetched:
    """Webseite abrufen und Rohtext gewinnen (trafilatura, sonst JSON-LD). Bot-Sperren werden nicht umgangen,
    außer bei ausdrücklich freigeschalteten Quellen (media_config.impersonate)."""
    src = art.source
    if art.extract_status == "feed" and art.body_text:
        return Fetched(art.body_text, "feed")
    if not should_fetch_fulltext(src):
        return Fetched(None, "paywall" if src.paywall == "hard" else "skipped")
    try:
        async with host_sem:
            if (src.media_config or {}).get("impersonate"):
                r = await _impersonate_get(art.url_canonical, _credentials_headers(src, art.url_canonical))
            elif (src.media_config or {}).get("via_curl"):
                r = await _curl_get(art.url_canonical)  # gleicher Abrufweg wie beim Feed (z. B. UN News)
            else:
                r = await client.get(art.url_canonical, headers=source_headers(src) | _credentials_headers(src, art.url_canonical))
    except Exception as exc:  # noqa: BLE001
        log.debug("extract failed %s: %s", art.url_canonical, exc)
        return Fetched(None, "error")
    if r.status_code == 402:
        return Fetched(None, "paywall")
    if r.status_code >= 400:
        return Fetched(None, f"http_{r.status_code}")
    html = r.text
    if not art.image_url:
        art.image_url = await asyncio.to_thread(page_image, html)
    body = await asyncio.to_thread(extract_text, html, art.url_canonical)
    if is_consent_page(str(r.url), body):
        return Fetched(None, "consent")
    ld = await asyncio.to_thread(jsonld_body, html)
    if ld and len(ld) > 1.2 * len(body or ""):
        return Fetched(ld, "jsonld")
    return Fetched(body, "ok")


def finish(art: Article, f: Fetched, learned: set[str]) -> None:
    """Bereinigen, Länge prüfen, Status setzen."""
    body = clean_body(f.raw, learned) if f.raw else None
    status = f.status
    if body and len(body) >= MIN_FULLTEXT and len(body) > 1.5 * len(art.lead or ""):
        art.body_text = body
        art.is_teaser_only = False
    else:
        if art.body_text is not None:
            art.body_text = None  # z. B. zu kurzer Feed-Text
        art.is_teaser_only = True
        if status in ("ok", "feed", "jsonld"):
            status = "teaser"  # abgerufen, aber nur Teaser/Paywall-Stub
    art.extract_status = status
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

            async def run(a: Article) -> Fetched:
                async with global_sem:
                    return await _fetch_one(client, a, host_sems[urlsplit(a.url_canonical).netloc])

            fetched = await asyncio.gather(*(run(a) for a in arts))
        # Boilerplate: erst Zeilen der neuen Rohtexte zählen, dann mit dem gelernten Stand bereinigen
        by_src: dict[int, list[tuple]] = defaultdict(list)
        for a, f in zip(arts, fetched):
            if f.raw:
                by_src[a.source_id].append((f.raw, a.published_at or a.fetched_at))
        for sid, items in by_src.items():
            await learn(s, sid, items)
        learned = await learned_hashes(s, by_src)
        for a, f in zip(arts, fetched):
            finish(a, f, learned.get(a.source_id, set()))
        await s.commit()
        return len(arts)
