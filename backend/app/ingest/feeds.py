"""Feed-Poller: holt RSS/Atom-Feeds fälliger Quellen und legt neue Artikel an."""

import asyncio
import html
import logging
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.db.models import Article, Source
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

_TRACKING = re.compile(r"^(utm_|wt_|at_|ref$|ref_|xtor$|fbclid$|gclid$|mc_|cmp$|r$|source$|ns_)", re.I)
_TAGS = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, urlencode(query), ""))


def clean_text(raw: str | None, limit: int = 2000) -> str | None:
    if not raw:
        return None
    txt = _WS.sub(" ", html.unescape(_TAGS.sub(" ", raw))).strip()
    return txt[:limit] or None


def _entry_time(e: dict) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = e.get(key)
        if t:
            try:
                return datetime(*t[:6], tzinfo=UTC)
            except (TypeError, ValueError):
                pass
    for key in ("published", "updated"):
        if e.get(key):
            try:
                return parsedate_to_datetime(e[key]).astimezone(UTC)
            except (TypeError, ValueError):
                pass
    return None


def parse_entries(feed_bytes: bytes, now: datetime) -> list[dict]:
    parsed = feedparser.parse(feed_bytes)
    out = []
    for rank, e in enumerate(parsed.entries):
        link = e.get("link")
        title = clean_text(e.get("title"), 500)
        if not link or not title:
            continue
        lead = clean_text(e.get("summary") or e.get("description"))
        if lead == title:
            lead = None
        published = _entry_time(e)
        # Zukunftsdaten/Unsinn abfangen
        if published is None or published > now + timedelta(hours=1):
            published = now
        out.append({"url": canonical_url(link), "title": title, "lead": lead, "published_at": published, "feed_rank": min(rank, 32767)})
    return out


async def fetch_source(client: httpx.AsyncClient, source_id: int) -> int:
    """Alle Feeds einer Quelle holen. Gibt Anzahl neuer Artikel zurück."""
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        src = await s.get(Source, source_id)
        if src is None:
            return 0
        health = dict(src.health or {})
        validators = health.get("validators", {})
        new_total, errors = 0, []
        max_age = now - timedelta(days=3)

        for feed_url in src.feed_urls:
            headers = {}
            v = validators.get(feed_url, {})
            if v.get("etag"):
                headers["If-None-Match"] = v["etag"]
            if v.get("modified"):
                headers["If-Modified-Since"] = v["modified"]
            try:
                r = await client.get(feed_url, headers=headers)
                if r.status_code == 304:
                    continue
                r.raise_for_status()
                entries = [e for e in parse_entries(r.content, now) if e["published_at"] >= max_age]
                if not entries and not feedparser.parse(r.content).entries:
                    raise ValueError("Feed enthält keine Einträge / nicht parsebar")
                if entries:
                    stmt = (
                        insert(Article)
                        .values([{"url_canonical": e["url"], "title": e["title"], "lead": e["lead"], "published_at": e["published_at"], "feed_rank": e["feed_rank"], "source_id": src.id, "language": src.language, "state": "new"} for e in entries])
                        .on_conflict_do_nothing(index_elements=["url_canonical"])
                        .returning(Article.id)
                    )
                    new_total += len((await s.execute(stmt)).all())
                # Validatoren erst nach erfolgreichem Speichern merken
                validators[feed_url] = {"etag": r.headers.get("etag"), "modified": r.headers.get("last-modified")}
            except Exception as exc:  # noqa: BLE001 – Fehler pro Feed protokollieren, Rest weiterlaufen lassen
                errors.append(f"{feed_url}: {type(exc).__name__}: {str(exc)[:200]}")

        health.update(
            validators=validators,
            status="error" if errors and len(errors) == len(src.feed_urls) else "ok",
            last_error=errors[0] if errors else None,
            consecutive_errors=(health.get("consecutive_errors", 0) + 1) if errors else 0,
            last_new=new_total,
            last_ok_at=health.get("last_ok_at") if errors else now.isoformat(),
        )
        src.health = health
        src.last_fetch_at = now
        await s.commit()
        if errors:
            log.warning("source %s: %s", src.slug, "; ".join(errors))
        return new_total


def make_client() -> httpx.AsyncClient:
    st = get_settings()
    return httpx.AsyncClient(
        timeout=st.http_timeout,
        follow_redirects=True,
        headers={"User-Agent": st.user_agent, "Accept-Language": "de,en;q=0.8"},
        limits=httpx.Limits(max_connections=st.fetch_concurrency * 2),
    )


async def fetch_due_sources(force: bool = False) -> dict:
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        q = select(Source.id, Source.fetch_interval_min, Source.last_fetch_at, Source.health).where(Source.active)
        rows = (await s.execute(q)).all()
    due = []
    for sid, interval, last, health in rows:
        # Backoff für dauerhaft fehlerhafte Quellen (max. 6 h)
        errs = (health or {}).get("consecutive_errors", 0)
        eff = min(interval * (2 ** min(errs, 5)), 360)
        if force or last is None or last + timedelta(minutes=eff) <= now:
            due.append(sid)

    sem = asyncio.Semaphore(get_settings().fetch_concurrency)
    async with make_client() as client:

        async def run(sid: int) -> int:
            async with sem:
                return await fetch_source(client, sid)

        results = await asyncio.gather(*(run(sid) for sid in due))
    return {"sources": len(due), "new_articles": sum(results)}


async def _cli() -> None:
    logging.basicConfig(level=logging.INFO)
    print(await fetch_due_sources(force=True))


if __name__ == "__main__":
    asyncio.run(_cli())
