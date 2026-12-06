"""Transkripte für Video-/Audio-Beiträge.

Reihenfolge je Beitrag:
1. Untertitel – YouTube über yt-dlp (mit Cookies eines Google-Kontos, Server-IPs sind sonst gesperrt),
   Mediathek als VTT/TTML-Datei.
2. Whisper (lokal, faster-whisper „small“ int8) – nur Quellen mit transcribe=true, Tageslimit in Minuten.
3. Sonst bleibt es bei Titel + Beschreibung (transcript_state = skipped).

Danach: body_text = Transkript, Embedding/Entitäten werden neu berechnet (Story-Zuordnung bleibt).
Läuft im eigenen Container „media“ (Queue media, 1 Job, Speicherlimit), Dateien nur auf dem Volume /data/media.
"""

import asyncio
import html
import logging
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import httpx
from sqlalchemy import func, select

from app.db.models import Article, LlmSettings, Source
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

MEDIA_DIR = Path("/data/media")
WORK_DIR = MEDIA_DIR / "work"
COOKIES = MEDIA_DIR / "secrets" / "youtube_cookies.txt"
MODEL_DIR = Path("/models/whisper")
MAX_TRANSCRIPT = 60000
MAX_AGE = timedelta(days=3)
MAX_WHISPER_MIN = 120  # längere Beiträge werden nicht per Whisper transkribiert
RUN_SECONDS = 9 * 60  # ein Lauf arbeitet höchstens so lange (Takt 10 Min.)
YT_PER_RUN = 6  # YouTube-Abfragen je Lauf drosseln (Konto unauffällig halten)


class CookiesExpired(Exception):
    pass


# ---------- Untertitel-Parser ----------
_TAG = re.compile(r"<[^>]+>")
_TS = re.compile(r"^\d{2}:\d{2}[:.]\d{2}")


def parse_vtt(text: str) -> str:
    """WebVTT → Fließtext. YouTube-Auto-Untertitel wiederholen Zeilen („rollende“ Captions) – Dubletten entfernen."""
    lines, last = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line == "WEBVTT" or "-->" in line or _TS.match(line) or line.isdigit() or line.startswith(("Kind:", "Language:", "NOTE", "STYLE")):
            continue
        line = html.unescape(_TAG.sub("", line)).strip()
        if line and line != last:
            lines.append(line)
            last = line
    # aufeinanderfolgende Überlappungen („a b c“ / „b c d“) bei Auto-Captions zusammenziehen
    out: list[str] = []
    for line in lines:
        if out and line.startswith(out[-1]):
            out[-1] = line
        elif not out or out[-1] != line:
            out.append(line)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def parse_ttml(text: str) -> str:
    """TTML/EBU-TT (ARD/ZDF) → Fließtext."""
    parts = re.findall(r"<(?:tt:)?p\b[^>]*>(.*?)</(?:tt:)?p>", text, re.S | re.I)
    out = []
    for p in parts:
        p = re.sub(r"<(?:tt:)?br\s*/?>", " ", p, flags=re.I)
        p = html.unescape(_TAG.sub("", p)).strip()
        if p and (not out or out[-1] != p):
            out.append(p)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def parse_subtitles(text: str) -> str:
    return parse_vtt(text) if text.lstrip().startswith("WEBVTT") else parse_ttml(text)


# ---------- YouTube ----------
def _yt_opts(tmp: Path, **extra) -> dict:
    opts = {
        "quiet": True, "no_warnings": True, "noprogress": True, "outtmpl": str(tmp / "%(id)s.%(ext)s"),
        "socket_timeout": 30, "retries": 2,
    }
    if COOKIES.is_file():
        opts["cookiefile"] = str(COOKIES)
    opts.update(extra)
    return opts


def _yt_call(url: str, opts: dict) -> dict:
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL(opts) as y:
            return y.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if "Sign in to confirm" in msg or "cookies" in msg.lower() and "sign in" in msg.lower():
            raise CookiesExpired(msg[:200]) from e
        raise


class RateLimited(Exception):
    pass


def pick_track(info: dict, lang: str | None) -> tuple[str, str] | None:
    """Genau eine Untertitelspur wählen: manuell (Quellsprache, dann de/en) vor automatisch (nur Originalspur, keine Übersetzungen)."""
    langs = list(dict.fromkeys([lang or "de", "de", "en"]))
    manual, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    for kind, pool, keys in (("manual", manual, langs), ("auto", auto, [f"{x}-orig" for x in langs] + langs)):
        for k in keys:
            vtt = next((f["url"] for f in pool.get(k) or [] if f.get("ext") == "vtt"), None)
            if vtt:
                return k, vtt
    return None


def youtube_subtitles(url: str, lang: str | None) -> tuple[str | None, int | None]:
    """Untertitel → (Text, Dauer in s). Nur eine einzige Untertitel-Anfrage je Video (sonst 429)."""
    import yt_dlp

    opts = _yt_opts(WORK_DIR, skip_download=True, ignore_no_formats_error=True)
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=False)
            track = pick_track(info, lang)
            if not track:
                return None, info.get("duration")
            body = y.urlopen(track[1]).read().decode("utf-8", "ignore")
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if "Sign in to confirm" in msg:
            raise CookiesExpired(msg[:200]) from e
        if "429" in msg:
            raise RateLimited(msg[:200]) from e
        raise
    except yt_dlp.networking.exceptions.HTTPError as e:
        if e.status == 429:
            raise RateLimited("HTTP 429") from e
        raise
    return (parse_vtt(body) or None), info.get("duration")


def youtube_audio(url: str, dest: Path) -> Path:
    with tempfile.TemporaryDirectory(dir=WORK_DIR) as d:
        info = _yt_call(url, _yt_opts(Path(d), format="bestaudio/best"))
        f = next(Path(d).glob(f"{info['id']}.*"))
        target = dest / f.name
        shutil.move(f, target)
        return target


# ---------- Whisper ----------
@lru_cache
def _whisper():
    from faster_whisper import WhisperModel

    return WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=3, download_root=str(MODEL_DIR))


CHUNK_S = 600  # Whisper verarbeitet lange Beiträge in 10-Minuten-Stücken (Speicher bleibt konstant)


def _chunk_wav(src: str, dest: Path, start: int) -> Path:
    """Ausschnitt einer Audio-/Videoquelle (Datei oder URL) → 16 kHz Mono-WAV, ohne das Video komplett herunterzuladen."""
    out = dest / "chunk.wav"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", str(start), "-i", src, "-t", str(CHUNK_S), "-vn", "-ac", "1", "-ar", "16000", str(out)],
        check=True, timeout=CHUNK_S,
    )
    return out


def _load_wav(path: Path):
    """16-kHz-Mono-WAV (von ffmpeg erzeugt) → float32-Array; umgeht PyAV-Versionskonflikte in faster-whisper."""
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def whisper(src: str, lang: str | None, max_minutes: int = MAX_WHISPER_MIN) -> tuple[str, float]:
    """Quelle stückweise transkribieren → (Text, transkribierte Sekunden)."""
    parts, total = [], 0.0
    with tempfile.TemporaryDirectory(dir=WORK_DIR) as d:
        for start in range(0, max_minutes * 60, CHUNK_S):
            audio = _load_wav(_chunk_wav(src, Path(d), start))
            if len(audio) < 16000:  # < 1 s: Ende erreicht
                break
            segments, _ = _whisper().transcribe(audio, language=lang, vad_filter=True, beam_size=1)
            parts.append(" ".join(seg.text.strip() for seg in segments))
            total += len(audio) / 16000
            del audio
            if total < start + CHUNK_S - 1:
                break
    return re.sub(r"\s+", " ", " ".join(parts)).strip(), total


# ---------- Ablauf ----------
async def whisper_minutes_today(s) -> float:
    day0 = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    v = await s.scalar(
        select(func.coalesce(func.sum(Article.duration_s), 0)).where(Article.transcript_source == "whisper", Article.transcribed_at >= day0)
    )
    return float(v or 0) / 60


async def _store(art_id: int, text: str, source: str, duration: int | None) -> None:
    """Transkript speichern; Embedding/Entitäten erneuert der normale Worker (state „reenrich“) –
    der Medien-Container lädt so keine NLP-Modelle."""
    async with SessionLocal() as s:
        a = await s.get(Article, art_id)
        a.body_text = text[:MAX_TRANSCRIPT]
        a.is_teaser_only = False
        a.transcript_source, a.transcript_state, a.transcribed_at = source, "done", datetime.now(UTC)
        a.duration_s = a.duration_s or (int(duration) if duration else None)
        if a.state in ("enriched", "clustered"):
            a.state = "reenrich"
        await s.commit()


async def _set_state(art_id: int, state: str) -> None:
    async with SessionLocal() as s:
        a = await s.get(Article, art_id)
        a.transcript_state = state
        await s.commit()


async def set_youtube_status(state: str, error: str | None = None) -> None:
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        st = dict(cfg.youtube_status or {})
        st.update(state=state, checked_at=datetime.now(UTC).isoformat(), error=error)
        if state == "ok":
            st["last_ok_at"] = st["checked_at"]
        cfg.youtube_status = st
        await s.commit()


async def transcribe_pending() -> dict:
    started = datetime.now(UTC)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    done = {"subtitles": 0, "whisper": 0, "skipped": 0, "failed": 0}
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        # zu alte Beiträge nicht mehr nachholen
        old = (await s.scalars(select(Article).where(Article.transcript_state == "pending", Article.fetched_at < started - MAX_AGE))).all()
        for a in old:
            a.transcript_state = "skipped"
        await s.commit()
        rows = (
            await s.execute(
                select(Article.id, Article.url_canonical, Article.media_url, Article.media_type, Article.duration_s, Source.kind, Source.transcribe, Source.language)
                .join(Source, Source.id == Article.source_id)
                .where(Article.transcript_state == "pending")
                .order_by(Article.published_at.desc().nulls_last())
                .limit(40)
            )
        ).all()
        yt_ok = cfg.youtube_transcripts and COOKIES.is_file() and (cfg.youtube_status or {}).get("state") != "expired"
        whisper_left = (cfg.whisper_daily_minutes - await whisper_minutes_today(s)) if cfg.whisper_enabled else 0
    yt_calls = 0
    for r in rows:
        if (datetime.now(UTC) - started).total_seconds() > RUN_SECONDS:
            break
        lang = (r.language or "de")[:2]
        try:
            text, source, dur = None, None, r.duration_s
            if r.kind == "youtube":
                if not yt_ok or yt_calls >= YT_PER_RUN:
                    continue  # wartet auf (gültige) Google-Anmeldung bzw. nächsten Lauf
                yt_calls += 1
                text, dur = await asyncio.to_thread(youtube_subtitles, r.media_url or r.url_canonical, lang)
                await set_youtube_status("ok")
                source = "subtitles" if text else None
                if not text and r.transcribe and whisper_left > 0 and (dur or 0) <= MAX_WHISPER_MIN * 60:
                    with tempfile.TemporaryDirectory(dir=WORK_DIR) as d:
                        f = await asyncio.to_thread(youtube_audio, r.media_url or r.url_canonical, Path(d))
                        text, dur = await asyncio.to_thread(whisper, str(f), lang)
                    source = "whisper"
            else:
                url = r.media_url or ""
                if url and not re.search(r"\.(mp4|m4a|mp3|ogg|webm|aac|wav)(\?|$)", url, re.I):
                    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
                        resp = await c.get(url)
                        resp.raise_for_status()
                    text, source = parse_subtitles(resp.text) or None, "subtitles"
                elif url and r.transcribe and whisper_left > 0 and (r.duration_s or 0) <= MAX_WHISPER_MIN * 60:
                    text, dur = await asyncio.to_thread(whisper, url, lang)
                    source = "whisper"
            if text and len(text) > 200:
                await _store(r.id, text, source, dur)
                done[source] += 1
                if source == "whisper":
                    whisper_left -= (dur or 0) / 60
            else:
                await _set_state(r.id, "skipped")
                done["skipped"] += 1
        except RateLimited as e:
            log.warning("YouTube drosselt (429), Pause bis zum nächsten Lauf: %s", e)
            yt_ok = False
        except CookiesExpired as e:
            log.warning("YouTube-Cookies ungültig: %s", e)
            await set_youtube_status("expired", str(e)[:200])
            yt_ok = False
        except Exception as e:  # noqa: BLE001
            log.warning("Transkript %s fehlgeschlagen: %s: %s", r.id, type(e).__name__, str(e)[:200])
            await _set_state(r.id, "failed")
            done["failed"] += 1
    return done
