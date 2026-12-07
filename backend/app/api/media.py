"""Medien: lokal zwischengespeicherte Vorschaubilder."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Article
from app.db.session import get_session
from app.media.thumbs import MEDIA_DIR

router = APIRouter(tags=["media"])


@router.get("/media/thumb/{article_id}")
async def thumb(article_id: int, s: AsyncSession = Depends(get_session)):
    a = await s.get(Article, article_id)
    if a is None or not a.thumb_path:
        raise HTTPException(404)
    f = MEDIA_DIR / a.thumb_path
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800, immutable"})


# ---------- Einstellungen & Status ----------
from datetime import UTC, datetime, timedelta  # noqa: E402

from fastapi import Body  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from app.db.models import LlmSettings, Source  # noqa: E402

TEST_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # stabiles, öffentliches Testvideo


class MediaSettings(BaseModel):
    media_thumbs: bool
    whisper_enabled: bool
    whisper_daily_minutes: int = Field(ge=0, le=1440)
    youtube_transcripts: bool
    transcribe_every_min: int = Field(ge=2, le=120)
    youtube_per_run: int = Field(ge=0, le=60)
    youtube_gap_s: int = Field(ge=0, le=600)


async def _status(s: AsyncSession, cfg: LlmSettings) -> dict:
    from app.media.transcripts import COOKIES, whisper_minutes_today

    since = datetime.now(UTC) - timedelta(days=1)
    rows = (
        await s.execute(
            select(Source.kind, Article.transcript_state, func.count())
            .join(Source, Source.id == Article.source_id)
            .where(Article.transcript_state.is_not(None), Article.fetched_at >= since - timedelta(days=2))
            .group_by(Source.kind, Article.transcript_state)
        )
    ).all()
    by: dict[str, dict[str, int]] = {}
    for kind, state, n in rows:
        by.setdefault(kind, {})[state] = n
    thumbs = await s.scalar(select(func.count()).where(Article.thumb_path.is_not(None), Article.thumb_path != "", Article.fetched_at >= since)) or 0
    return {
        "transcripts": by,
        "whisper_minutes_today": round(await whisper_minutes_today(s), 1),
        "thumbs_24h": thumbs,
        "youtube": {**(cfg.youtube_status or {}), "cookies_present": COOKIES.is_file()},
    }


def _out(cfg: LlmSettings) -> dict:
    return MediaSettings.model_validate(cfg, from_attributes=True).model_dump()


@router.get("/settings/media")
async def get_media_settings(s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    return {**_out(cfg), "status": await _status(s, cfg)}


@router.put("/settings/media")
async def put_media_settings(body: MediaSettings, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    for k, v in body.model_dump().items():
        setattr(cfg, k, v)
    await s.commit()
    return {**_out(cfg), "status": await _status(s, cfg)}


def _check_cookies() -> tuple[bool, str | None]:
    import asyncio  # noqa: F401

    from app.media.transcripts import WORK_DIR, CookiesExpired, RateLimited, youtube_subtitles

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    try:
        youtube_subtitles(TEST_VIDEO, "en")
        return True, None
    except RateLimited:
        return True, None  # Anmeldung ok, YouTube drosselt nur gerade
    except CookiesExpired as e:
        return False, "Google lehnt die Anmeldung ab (Cookies ungültig oder abgelaufen): " + str(e)[:120]
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:160]}"


@router.put("/settings/youtube/cookies")
async def put_youtube_cookies(cookies: str = Body(..., media_type="text/plain")):
    """Cookies (Netscape-cookies.txt) eines Google-Kontos speichern und sofort testen. Nie in DB/Logs."""
    import asyncio
    import os

    from app.media.transcripts import COOKIES, set_youtube_status

    lines = [ln for ln in cookies.splitlines() if ln.strip() and not ln.startswith("#")]
    if not any("youtube.com" in ln and len(ln.split("\t")) >= 7 for ln in lines):
        raise HTTPException(422, "Keine YouTube-Cookies im Netscape-Format gefunden")
    COOKIES.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(COOKIES.parent, 0o700)
    tmp = COOKIES.with_suffix(".new")
    tmp.write_text("# Netscape HTTP Cookie File\n" + "\n".join(lines) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(COOKIES)
    ok, err = await asyncio.to_thread(_check_cookies)
    await set_youtube_status("ok" if ok else "expired", err)
    return {"ok": ok, "error": err}


@router.delete("/settings/youtube/cookies", status_code=204)
async def delete_youtube_cookies():
    from app.media.transcripts import COOKIES, set_youtube_status

    COOKIES.unlink(missing_ok=True)
    await set_youtube_status("missing")


@router.get("/articles/{article_id}/text")
async def article_text(article_id: int, s: AsyncSession = Depends(get_session)):
    """Volltext bzw. Transkript eines Artikels (für „Transkript anzeigen“ und später Vorlesen)."""
    a = await s.get(Article, article_id)
    if a is None:
        raise HTTPException(404)
    src = await s.get(Source, a.source_id)
    return {
        "id": a.id, "title": a.title, "source_name": src.name if src else "", "url": a.url_canonical, "published_at": a.published_at,
        "lead": a.lead, "text": a.body_text, "media_type": a.media_type, "media_url": a.media_url, "duration_s": a.duration_s,
        "transcript": a.transcript_source if a.transcript_state == "done" else a.transcript_state,
    }


@router.get("/media/transcripts")
async def transcript_queue(s: AsyncSession = Depends(get_session)):
    """Transkript-Warteschlange: wartende Beiträge mit Grund und geschätztem Zeitpunkt, zuletzt fertige (24 h)."""
    from app.media.transcripts import queue_info

    return await queue_info(s)
