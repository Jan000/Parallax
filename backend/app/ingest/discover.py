"""Quelle aus einer beliebigen URL ermitteln: Webseite (RSS/Atom-Autodiscovery), Feed-URL, YouTube-Kanal/-Video, Podcast."""

import re
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import feedparser
import httpx

from app.ingest.feeds import parse_entries

YT_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id="
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
_ALT = re.compile(r"<link[^>]+>", re.I)
COMMON_PATHS = ("/feed", "/feed/", "/rss", "/rss.xml", "/feed.xml", "/index.rss", "/atom.xml", "/?feed=rss2")


class DiscoveryError(Exception):
    pass


def _attr(tag: str, name: str) -> str | None:
    m = re.search(rf'{name}\s*=\s*["\']([^"\']+)["\']', tag, re.I)
    return m.group(1) if m else None


def feed_links(html: str, base: str) -> list[str]:
    """<link rel="alternate" type="application/rss+xml|atom+xml" href=…> aus HTML."""
    out = []
    for tag in _ALT.findall(html):
        if (_attr(tag, "rel") or "").lower() != "alternate":
            continue
        if "rss" in (_attr(tag, "type") or "").lower() or "atom" in (_attr(tag, "type") or "").lower():
            href = _attr(tag, "href")
            if href:
                out.append(urljoin(base, href))
    return list(dict.fromkeys(out))


def _is_youtube(url: str) -> bool:
    host = urlsplit(url).netloc.lower()
    return host.endswith("youtube.com") or host == "youtu.be"


async def _youtube_channel(client: httpx.AsyncClient, url: str) -> str:
    m = re.search(r"channel_id=(UC[\w-]{22})|/channel/(UC[\w-]{22})", url)
    if m:
        return m.group(1) or m.group(2)
    r = await client.get(url, headers={"User-Agent": UA, "Accept-Language": "de-DE"}, cookies={"SOCS": "CAI"})
    m = re.search(r'"externalId":"(UC[\w-]{22})"', r.text) or re.search(r'"channelId":"(UC[\w-]{22})"', r.text)
    if not m:
        raise DiscoveryError("YouTube-Kanal nicht gefunden")
    return m.group(1)


def _parse(content: bytes) -> feedparser.FeedParserDict | None:
    p = feedparser.parse(content)
    return p if p.entries else None


def _result(kind: str, feed_url: str, parsed, homepage: str) -> dict:
    now = datetime.now(UTC)
    entries = parse_entries(_raw_cache[feed_url], now)[:8]
    if kind == "rss" and sum(1 for e in entries if e["media_type"] == "audio") >= max(1, len(entries) // 2):
        kind = "podcast"
    lang = (parsed.feed.get("language") or "")[:2].lower() or None
    return {
        "kind": kind,
        "name": (parsed.feed.get("title") or urlsplit(homepage).netloc).strip()[:120],
        "url": parsed.feed.get("link") or homepage,
        "feed_url": feed_url,
        "language": lang if lang in ("de", "en", "fr", "es", "it") else None,
        "preview": [
            {"title": e["title"], "published_at": e["published_at"], "image_url": e["image_url"], "media_type": e["media_type"]}
            for e in entries
        ],
    }


_raw_cache: dict[str, bytes] = {}


async def _try_feed(client: httpx.AsyncClient, url: str):
    try:
        r = await client.get(url, headers={"User-Agent": UA})
        if r.status_code != 200:
            return None
        p = _parse(r.content)
        if p:
            _raw_cache[url] = r.content
        return p
    except httpx.HTTPError:
        return None


async def discover(url: str) -> dict:
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        if _is_youtube(url):
            cid = await _youtube_channel(client, url)
            feed = YT_FEED + cid
            p = await _try_feed(client, feed)
            if not p:
                raise DiscoveryError("YouTube-Kanal hat keinen abrufbaren Feed")
            res = _result("youtube", feed, p, f"https://www.youtube.com/channel/{cid}")
            res["url"] = f"https://www.youtube.com/channel/{cid}"
            return res
        # 1) URL ist selbst ein Feed?
        p = await _try_feed(client, url)
        if p:
            return _result("rss", url, p, url)
        # 2) Autodiscovery im HTML, 3) übliche Pfade
        try:
            r = await client.get(url, headers={"User-Agent": UA})
            html = r.text
            base = str(r.url)
        except httpx.HTTPError as e:
            raise DiscoveryError(f"Seite nicht erreichbar: {type(e).__name__}") from e
        root = f"{urlsplit(base).scheme}://{urlsplit(base).netloc}"
        for cand in feed_links(html, base) + [root + path for path in COMMON_PATHS]:
            p = await _try_feed(client, cand)
            if p:
                return _result("rss", cand, p, root)
    raise DiscoveryError("Kein RSS-/Atom-Feed gefunden")
