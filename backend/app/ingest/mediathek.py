"""ARD/ZDF/… Mediatheken über die öffentliche MediathekViewWeb-API (Sendungen statt RSS).

media_config einer Quelle: {"queries": [{"topic": "tagesschau", "title": "20:00 Uhr", "channel": "ARD"}], "min_duration": 300}
Jede Abfrage verknüpft die angegebenen Felder (UND). Untertitel-URL (falls vorhanden) wird bevorzugt transkribiert,
sonst die Videodatei per Whisper (nur bei Quellen mit transcribe=true).
"""

from datetime import UTC, datetime

import httpx

API = "https://mediathekviewweb.de/api/query"


def _query(q: dict, size: int) -> dict:
    return {
        "queries": [{"fields": [f], "query": q[f]} for f in ("topic", "title", "channel") if q.get(f)],
        "sortBy": "timestamp", "sortOrder": "desc", "future": False, "size": size,
    }


def to_entries(results: list[dict], min_duration: int = 0) -> list[dict]:
    out = []
    for rank, r in enumerate(results):
        if not r.get("url_website") or (r.get("duration") or 0) < min_duration:
            continue
        sub = (r.get("url_subtitle") or "").strip()
        title = r.get("title") or ""
        topic = r.get("topic") or ""
        out.append({
            "url": r["url_website"],
            "title": title if topic.lower() in title.lower() else f"{topic}: {title}",
            "lead": (r.get("description") or "")[:2000] or None,
            "published_at": datetime.fromtimestamp(r["timestamp"], UTC),
            "feed_rank": rank,
            "media_type": "video",
            # Untertitel bevorzugt (kostenlos, exakt); sonst Videodatei für Whisper
            "media_url": sub or r.get("url_video_low") or r.get("url_video"),
            "image_url": None,
            "duration_s": r.get("duration"),
        })
    return out


async def fetch(client: httpx.AsyncClient, cfg: dict, size: int = 10) -> list[dict]:
    entries: list[dict] = []
    for q in cfg.get("queries", []):
        r = await client.post(API, content=__import__("json").dumps(_query(q, size)), headers={"Content-Type": "text/plain"})
        r.raise_for_status()
        entries += to_entries(r.json()["result"]["results"], cfg.get("min_duration", 0))
    return entries
