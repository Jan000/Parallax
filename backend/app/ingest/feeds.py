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
PLAIN_UA = "Parallax/0.1 (personal news reader)"


def source_headers(src) -> dict:
    """Quellenspezifische Kopfzeilen. media_config.plain_ua: schlichte Feedreader-Kennung ohne „Mozilla/5.0“
    (FAZ antwortet browserähnlichen Kennungen aus Rechenzentren mit 302 ohne Ziel, Feedreader sind erlaubt)."""
    return {"User-Agent": PLAIN_UA} if (src.media_config or {}).get("plain_ua") else {}


BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


async def _curl_get(url: str) -> httpx.Response:
    """Feed per curl abrufen (eigene TLS-Signatur) und als httpx.Response zurückgeben."""
    proc = await asyncio.create_subprocess_exec(
        "curl", "-sSL", "--max-time", "30", "--max-filesize", "20000000", "-A", BROWSER_UA, "-w", "\n%{http_code} %{url_effective}", url,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise httpx.ConnectError(f"curl: {err.decode(errors='replace').strip()[:200]}")
    body, _, tail = out.rpartition(b"\n")
    code, _, final = tail.decode(errors="replace").partition(" ")
    # Request-URL = Endadresse nach Weiterleitungen (für die Erkennung von Zustimmungsseiten)
    return httpx.Response(int(code or 0), content=body, request=httpx.Request("GET", final.strip() or url))


async def _impersonate_get(url: str, headers: dict | None = None) -> httpx.Response:
    """Abruf mit Browser-Fingerabdruck (curl_cffi, Chrome) – nur für Quellen mit media_config.impersonate, also
    bewusst freigeschaltete Ausnahmen von „Bot-Sperren nicht umgehen“ (SZ, 12/2026). Ergebnis als httpx.Response."""
    from curl_cffi.requests import AsyncSession

    h = {k: v for k, v in (headers or {}).items() if k.lower() != "user-agent"}  # Kennung passend zum Fingerabdruck
    async with AsyncSession(impersonate="chrome", timeout=30) as c:
        r = await c.get(url, headers={"Accept-Language": "de,en;q=0.8"} | h, allow_redirects=True, max_redirects=10)
    resp_headers = {k: v for k, v in r.headers.items() if k.lower() in ("etag", "last-modified", "content-type")}
    return httpx.Response(r.status_code, content=r.content, headers=resp_headers, request=httpx.Request("GET", str(r.url) or url))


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


_BLOCK_END = re.compile(r"</(p|div|h[1-6]|li|blockquote|tr)>|<br\s*/?>", re.I)


def html_text(raw: str | None, limit: int = 20_000) -> str | None:
    """HTML aus content:encoded in Text mit Absätzen umwandeln."""
    if not raw:
        return None
    txt = html.unescape(_TAGS.sub(" ", _BLOCK_END.sub("\n", raw)))
    lines = [_WS.sub(" ", ln).strip() for ln in txt.split("\n")]
    return "\n".join(ln for ln in lines if ln)[:limit] or None


def feed_body(e: dict) -> str | None:
    """Vom Feed mitgelieferter Volltext (content:encoded), falls deutlich länger als der Vorspann."""
    best = max((c.get("value") or "" for c in e.get("content") or []), key=len, default="")
    return html_text(best)


def rewrite_link(url: str, cfg: dict | None) -> str:
    """Quellenspezifische Umschreibung der Feed-Links (media_config.link_rewrite = [alt, neu]),
    z. B. UN News: /feed/view/en/story/… → /en/story/… (die Feed-Adresse liefert 404)."""
    rw = (cfg or {}).get("link_rewrite")
    if rw and len(rw) == 2 and rw[0] in url:
        return url.replace(rw[0], rw[1], 1)
    return url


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


def _duration(v) -> int | None:
    """itunes:duration / media:content duration → Sekunden ('1:02:03', '62:03', '3723')."""
    if not v:
        return None
    try:
        parts = [int(float(p)) for p in str(v).strip().split(":")]
    except ValueError:
        return None
    sec = 0
    for p in parts:
        sec = sec * 60 + p
    return sec or None


def media_of(e: dict, feed_image: str | None = None) -> dict:
    """Bild, Medientyp und Mediendatei eines Feed-Eintrags (RSS media:*, enclosure, YouTube, Podcast)."""
    image = None
    for t in e.get("media_thumbnail") or []:
        if t.get("url"):
            image = t["url"]
            break
    media_type, media_url, duration = "text", None, _duration(e.get("itunes_duration"))
    for m in e.get("media_content") or []:
        url, typ, medium = m.get("url"), (m.get("type") or ""), (m.get("medium") or "")
        if not url:
            continue
        if medium == "image" or typ.startswith("image/"):
            image = image or url
        elif medium in ("video", "audio") or typ.startswith(("video/", "audio/")):
            media_type = "video" if (medium == "video" or typ.startswith("video/")) else "audio"
            media_url = url
            duration = duration or _duration(m.get("duration"))
    for enc in e.get("enclosures") or []:
        href, typ = enc.get("href"), (enc.get("type") or "")
        if not href:
            continue
        if typ.startswith("image/"):
            image = image or href
        elif typ.startswith("audio/") and media_type == "text":
            media_type, media_url = "audio", href
        elif typ.startswith("video/") and media_type == "text":
            media_type, media_url = "video", href
    if e.get("yt_videoid"):
        media_type, media_url = "video", f"https://www.youtube.com/watch?v={e['yt_videoid']}"
        image = image or f"https://i.ytimg.com/vi/{e['yt_videoid']}/hqdefault.jpg"
    if not image and isinstance(e.get("image"), dict):
        image = e["image"].get("href")
    return {"image_url": image or (feed_image if media_type != "text" else None), "media_type": media_type, "media_url": media_url, "duration_s": duration}


def parse_entries(feed_bytes: bytes, now: datetime) -> list[dict]:
    parsed = feedparser.parse(feed_bytes)
    feed_image = (parsed.feed.get("image") or {}).get("href") if isinstance(parsed.feed.get("image"), dict) else None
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
        # YouTube-Beschreibungen sind lang; als Vorspann reichen 2000 Zeichen (clean_text)
        lead = lead or clean_text((e.get("media_description") or ""))
        out.append({"url": canonical_url(link), "title": title, "lead": lead, "published_at": published, "feed_rank": min(rank, 32767),
                    "body": feed_body(e), **media_of(e, feed_image)})
    return out


def _row(src: Source, e: dict) -> dict:
    """Neuer Artikel aus Feed-Eintrag. Video/Audio: kein Volltext-Abruf (Webseite liefert nichts Brauchbares),
    Transkript folgt über den Medien-Job; bis dahin zählen Titel + Beschreibung."""
    media = e.get("media_type", "text") != "text"
    row = {
        "url_canonical": canonical_url(rewrite_link(e["url"], src.media_config)), "title": e["title"], "lead": e["lead"],
        "published_at": e["published_at"], "feed_rank": e["feed_rank"],
        "source_id": src.id, "language": src.language, "state": "extracted" if media else "new",
        "media_type": e.get("media_type", "text"), "image_url": e.get("image_url"), "media_url": e.get("media_url"),
        "duration_s": e.get("duration_s"), "transcript_state": "pending" if media else None,
        "body_text": None, "extract_status": None,  # gleiche Schlüssel in allen Zeilen (Mehrfach-INSERT)
    }
    body = e.get("body")
    if not media and body and len(body) > 1.5 * len(e.get("lead") or ""):
        # Volltext aus dem Feed: Bereinigung und Längenprüfung folgen in der Extraktion, die Webseite wird nicht abgerufen
        row.update(body_text=body, extract_status="feed")
    return row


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

        if src.kind == "mediathek":
            from app.ingest import mediathek

            try:
                entries = [e for e in await mediathek.fetch(client, src.media_config or {}) if e["published_at"] >= max_age]
                if entries:
                    stmt = insert(Article).values([_row(src, e) for e in entries]).on_conflict_do_nothing(index_elements=["url_canonical"]).returning(Article.id)
                    new_total += len((await s.execute(stmt)).all())
            except Exception as exc:  # noqa: BLE001
                errors.append(f"mediathek: {type(exc).__name__}: {str(exc)[:200]}")

        for feed_url in src.feed_urls:
            headers = source_headers(src)
            v = validators.get(feed_url, {})
            if v.get("etag"):
                headers["If-None-Match"] = v["etag"]
            if v.get("modified"):
                headers["If-Modified-Since"] = v["modified"]
            try:
                if (src.media_config or {}).get("impersonate"):
                    r = await _impersonate_get(feed_url, headers)
                elif (src.media_config or {}).get("via_curl"):
                    r = await _curl_get(feed_url)  # manche Server sperren Pythons TLS-Signatur (z. B. UN News)
                else:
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
                        .values([_row(src, e) for e in entries])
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
            status="error" if errors and len(errors) >= max(len(src.feed_urls), 1) else "ok",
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
