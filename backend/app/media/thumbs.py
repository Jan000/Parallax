"""Vorschaubilder: einmal laden, auf 480 px verkleinern (WebP), lokal ablegen, über die API ausliefern.

Die App lädt Bilder so nur vom eigenen Server (schnell, datensparsam, Verlage sehen die Zugriffe nicht).
thumb_path = "" markiert einen fehlgeschlagenen Versuch (kein erneuter Versuch).
"""

import asyncio
import io
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select, text, update

from app.db.models import Article, LlmSettings
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

MEDIA_DIR = Path("/data/media")
THUMB_DIR = MEDIA_DIR / "thumbs"
WIDTH = 480
MAX_BYTES = 8 * 1024 * 1024
KEEP_DAYS = 30
UA = "Mozilla/5.0 (compatible; Parallax/1.0; +private news reader)"


def thumb_file(article_id: int) -> Path:
    return THUMB_DIR / str(article_id // 1000) / f"{article_id}.webp"


def make_thumb(data: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        if im.width > WIDTH:
            im = im.resize((WIDTH, max(1, round(im.height * WIDTH / im.width))), Image.LANCZOS)
        if im.width < 120 or im.height < 60:
            raise ValueError("zu klein (Tracking-Pixel/Logo)")
        out = io.BytesIO()
        im.save(out, "WEBP", quality=72, method=4)
        return out.getvalue()


async def _one(client: httpx.AsyncClient, art_id: int, url: str, sem: asyncio.Semaphore) -> str:
    async with sem:
        try:
            r = await client.get(url)
            r.raise_for_status()
            if len(r.content) > MAX_BYTES:
                raise ValueError("zu groß")
            data = await asyncio.to_thread(make_thumb, r.content)
            f = thumb_file(art_id)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
            return str(f.relative_to(MEDIA_DIR))
        except Exception as e:  # noqa: BLE001
            log.debug("thumb %s failed: %s", art_id, e)
            return ""


async def make_pending(batch: int = 60) -> int:
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if cfg is not None and not cfg.media_thumbs:
            return 0
        since = datetime.now(UTC) - timedelta(days=3)
        rows = (
            await s.execute(
                select(Article.id, Article.image_url)
                .where(Article.image_url.is_not(None), Article.thumb_path.is_(None), Article.fetched_at >= since)
                .order_by(Article.id.desc()).limit(batch)
            )
        ).all()
        if not rows:
            return 0
        sem = asyncio.Semaphore(6)
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA}) as client:
            paths = await asyncio.gather(*(_one(client, i, u, sem) for i, u in rows))
        for (i, _), p in zip(rows, paths):
            await s.execute(update(Article).where(Article.id == i).values(thumb_path=p))
        await s.commit()
        return sum(1 for p in paths if p)


async def cleanup() -> int:
    """Vorschaubilder älterer Artikel löschen (Speicher begrenzen)."""
    cutoff = datetime.now(UTC) - timedelta(days=KEEP_DAYS)
    async with SessionLocal() as s:
        rows = (await s.execute(select(Article.id, Article.thumb_path).where(Article.fetched_at < cutoff, Article.thumb_path.is_not(None), Article.thumb_path != ""))).all()
        for i, p in rows:
            (MEDIA_DIR / p).unlink(missing_ok=True)
        if rows:
            await s.execute(text("UPDATE articles SET thumb_path = '' WHERE id = ANY(:ids)"), {"ids": [i for i, _ in rows]})
            await s.commit()
    # Reste abgebrochener Transkriptionen (z. B. nach Neustart/Speicherlimit) – laufende sind jünger als 6 h
    import shutil
    import time

    work = MEDIA_DIR / "work"
    if work.exists():
        for p in work.iterdir():
            if time.time() - p.stat().st_mtime > 6 * 3600:
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    return len(rows)
