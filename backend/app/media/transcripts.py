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
import time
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
MAX_RUN_SECONDS = 50 * 60  # ein Lauf beginnt danach keinen neuen Beitrag mehr (laufender Whisper-Job wird fertig)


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


async def _store(art_id: int, text: str, source: str, duration: int | None, elapsed: float | None = None) -> None:
    """Transkript speichern; Embedding/Entitäten erneuert der normale Worker (state „reenrich“) –
    der Medien-Container lädt so keine NLP-Modelle."""
    async with SessionLocal() as s:
        a = await s.get(Article, art_id)
        a.body_text = text[:MAX_TRANSCRIPT]
        a.is_teaser_only = False
        a.transcript_source, a.transcript_state, a.transcribed_at = source, "done", datetime.now(UTC)
        a.transcribe_s = round(elapsed, 1) if elapsed is not None else None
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


MEDIA_FILE = re.compile(r"\.(mp4|m4a|mp3|ogg|webm|aac|wav|m3u8)(\?|$)", re.I)


def _pending_query(youtube: bool, limit: int):
    q = (
        select(Article.id, Article.url_canonical, Article.media_url, Article.media_type, Article.duration_s, Source.kind, Source.transcribe, Source.language)
        .join(Source, Source.id == Article.source_id)
        .where(Article.transcript_state == "pending", (Source.kind == "youtube") if youtube else (Source.kind != "youtube"))
        .order_by(Article.published_at.desc().nulls_last())
        .limit(limit)
    )
    return q


async def _save_run(started: datetime, done: dict, throttled: bool) -> None:
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        cfg.transcript_run = {
            "started_at": started.isoformat(), "finished_at": datetime.now(UTC).isoformat(), "result": done,
            "youtube_throttled": throttled,
        }
        await s.commit()


def due(cfg: LlmSettings, now: datetime) -> bool:
    """Der Job läuft jede Minute an; gearbeitet wird nur im eingestellten Takt."""
    last = (cfg.transcript_run or {}).get("started_at")
    if not last:
        return True
    return now - datetime.fromisoformat(last) >= timedelta(minutes=cfg.transcribe_every_min) - timedelta(seconds=30)


async def transcribe_pending(force: bool = False) -> dict | None:
    started = datetime.now(UTC)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    done = {"subtitles": 0, "whisper": 0, "skipped": 0, "failed": 0}
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if not force and not due(cfg, started):
            return None
        per_run, gap = cfg.youtube_per_run, cfg.youtube_gap_s
        run_seconds = min(MAX_RUN_SECONDS, max(120, cfg.transcribe_every_min * 60 - 60))
        # zu alte Beiträge nicht mehr nachholen
        old = (await s.scalars(select(Article).where(Article.transcript_state == "pending", Article.fetched_at < started - MAX_AGE))).all()
        for a in old:
            a.transcript_state = "skipped"
        await s.commit()
        yt_ok = cfg.youtube_transcripts and COOKIES.is_file() and (cfg.youtube_status or {}).get("state") != "expired"
        # YouTube und übrige Quellen getrennt abfragen: viele wartende YouTube-Videos dürfen
        # Mediathek/Podcasts nicht verdrängen. YouTube zuerst (kurze Abfragen), danach ggf. Whisper.
        rows = (await s.execute(_pending_query(True, per_run))).all() if yt_ok and per_run > 0 else []
        rows += (await s.execute(_pending_query(False, 30))).all()
        whisper_left = (cfg.whisper_daily_minutes - await whisper_minutes_today(s)) if cfg.whisper_enabled else 0
    yt_calls, throttled = 0, False
    for r in rows:
        if (datetime.now(UTC) - started).total_seconds() > run_seconds:
            break
        t0 = time.monotonic()
        lang = (r.language or "de")[:2]
        try:
            text, source, dur = None, None, r.duration_s
            if r.kind == "youtube":
                if not yt_ok or yt_calls >= per_run:
                    continue  # wartet auf (gültige) Google-Anmeldung bzw. nächsten Lauf
                if yt_calls and gap:
                    await asyncio.sleep(gap)  # Abstand zwischen YouTube-Abfragen (gegen 429)
                    t0 = time.monotonic()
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
                if url and not MEDIA_FILE.search(url):
                    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
                        resp = await c.get(url)
                        resp.raise_for_status()
                    text, source = parse_subtitles(resp.text) or None, "subtitles"
                elif url and r.transcribe and whisper_left > 0 and (r.duration_s or 0) <= MAX_WHISPER_MIN * 60:
                    text, dur = await asyncio.to_thread(whisper, url, lang)
                    source = "whisper"
            if text and len(text) > 200:
                await _store(r.id, text, source, dur, time.monotonic() - t0)
                done[source] += 1
                if source == "whisper":
                    whisper_left -= (dur or 0) / 60
            else:
                await _set_state(r.id, "skipped")
                done["skipped"] += 1
        except RateLimited as e:
            log.warning("YouTube drosselt (429), Pause bis zum nächsten Lauf: %s", e)
            yt_ok, throttled = False, True
        except CookiesExpired as e:
            log.warning("YouTube-Cookies ungültig: %s", e)
            await set_youtube_status("expired", str(e)[:200])
            yt_ok = False
        except Exception as e:  # noqa: BLE001
            log.warning("Transkript %s fehlgeschlagen: %s: %s", r.id, type(e).__name__, str(e)[:200])
            await _set_state(r.id, "failed")
            done["failed"] += 1
    await _save_run(started, done, throttled)
    return done


# ---------- Warteschlange (Anzeige in der App) ----------
async def timing(s, days: int = 7) -> list[dict]:
    """Bearbeitungszeit je Weg und Quellenart: Ø Sekunden je Beitrag und je Minute Video/Audio."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await s.execute(
            select(Article.transcript_source, Source.kind, func.count(), func.avg(Article.transcribe_s),
                   func.sum(Article.transcribe_s).filter(Article.duration_s > 0), func.sum(Article.duration_s))
            .join(Source, Source.id == Article.source_id)
            .where(Article.transcribe_s.is_not(None), Article.transcribed_at >= since)
            .group_by(Article.transcript_source, Source.kind)
            .order_by(Article.transcript_source, Source.kind)
        )
    ).all()
    out = []
    for src, kind, n, avg, total, dur in rows:
        # je Minute nur über Beiträge mit bekannter Länge
        per_min = round(float(total) / (float(dur) / 60), 2) if dur and total is not None else None
        out.append({"source": src, "kind": kind, "count": n, "avg_s": round(float(avg), 1),
                    "s_per_media_min": per_min, "media_min": round(float(dur or 0) / 60, 1)})
    return out


def next_run(now: datetime, every_min: int, last_start: datetime | None) -> datetime:
    """Nächster Lauf: Takt ab dem letzten Start, frühestens zur nächsten vollen Minute."""
    nxt = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if last_start:
        nxt = max(nxt, (last_start + timedelta(minutes=every_min) - timedelta(seconds=30)).replace(second=0, microsecond=0) + timedelta(minutes=1))
    return nxt


def _plan(kind: str, url: str | None, transcribe: bool, *, yt_block: str | None, whisper_enabled: bool, whisper_left: float) -> tuple[str, bool]:
    """→ (Beschreibung, wird im nächsten Lauf bearbeitet?) – spiegelt die Reihenfolge in transcribe_pending."""
    if kind == "youtube":
        return (yt_block, False) if yt_block else ("YouTube-Untertitel", True)
    if url and not MEDIA_FILE.search(url):
        return "Untertitel der Sendung", True
    if not url or not transcribe:
        return "Kein Untertitel, Whisper für diese Quelle aus – bleibt ohne Transkript", True
    if not whisper_enabled:
        return "Whisper ausgeschaltet", False
    if whisper_left <= 0:
        return "Whisper-Tageslimit erreicht – ab Mitternacht (UTC)", False
    return "Whisper (lokal)", True


async def queue_info(s) -> dict:
    now = datetime.now(UTC)
    cfg = await s.get(LlmSettings, 1)
    yt = cfg.youtube_status or {}
    run = cfg.transcript_run or {}
    yt_block = (
        "YouTube-Transkripte ausgeschaltet" if not cfg.youtube_transcripts
        else "Wartet auf Google-Anmeldung" if not COOKIES.is_file()
        else "Google-Anmeldung abgelaufen" if yt.get("state") == "expired"
        else None
    )
    whisper_left = (cfg.whisper_daily_minutes - await whisper_minutes_today(s)) if cfg.whisper_enabled else 0
    # tatsächlicher YouTube-Durchsatz der letzten 3 h (Drosselung durch YouTube eingerechnet)
    yt_done = await s.scalar(
        select(func.count()).select_from(Article).join(Source, Source.id == Article.source_id)
        .where(Source.kind == "youtube", Article.transcribed_at >= now - timedelta(hours=3))
    ) or 0
    every = timedelta(minutes=cfg.transcribe_every_min)
    per_run = min(float(cfg.youtube_per_run), max(1.0, yt_done / (180 / cfg.transcribe_every_min)))
    last = run.get("started_at")
    nxt = next_run(now, cfg.transcribe_every_min, datetime.fromisoformat(last) if last else None)
    rows = (
        await s.execute(
            select(Article.id, Article.title, Article.published_at, Article.fetched_at, Article.media_url, Article.media_type,
                   Article.duration_s, Source.name, Source.kind, Source.transcribe)
            .join(Source, Source.id == Article.source_id)
            .where(Article.transcript_state == "pending", Article.fetched_at >= now - MAX_AGE)
            .order_by(Article.published_at.desc().nulls_last())
        )
    ).all()
    items, yt_pos = [], 0
    for r in rows:
        reason, active = _plan(r.kind, r.media_url, r.transcribe, yt_block=yt_block, whisper_enabled=cfg.whisper_enabled, whisper_left=whisper_left)
        eta = None
        if active and r.kind == "youtube":
            eta = nxt + every * int(yt_pos // per_run)
            yt_pos += 1
        elif active:
            eta = nxt
        expires = r.fetched_at + MAX_AGE
        items.append({
            "id": r.id, "title": r.title, "source_name": r.name, "kind": r.kind, "media_type": r.media_type,
            "published_at": r.published_at, "duration_s": r.duration_s, "reason": reason,
            "eta_at": eta, "expires_at": expires, "expires_first": bool(eta and eta > expires),
        })
    recent = (
        await s.execute(
            select(Article.id, Article.title, Article.transcript_source, Article.transcribed_at, Article.duration_s, Source.name, Source.kind)
            .join(Source, Source.id == Article.source_id)
            .where(Article.transcript_state == "done", Article.transcribed_at >= now - timedelta(hours=24))
            .order_by(Article.transcribed_at.desc())
            .limit(1000)  # 24 h, praktisch vollständig
        )
    ).all()
    return {
        "now": now, "next_run_at": nxt, "run_every_min": cfg.transcribe_every_min, "timing": await timing(s),
        "last_run": run or None, "youtube_blocked": yt_block, "youtube_per_run": round(per_run, 1),
        "whisper_left_min": round(max(0.0, whisper_left), 1) if cfg.whisper_enabled else None,
        "whisper_unlimited": cfg.whisper_daily_minutes >= 1440,
        "pending": items,
        "recent": [
            {"id": r.id, "title": r.title, "source_name": r.name, "kind": r.kind, "source": r.transcript_source,
             "transcribed_at": r.transcribed_at, "duration_s": r.duration_s}
            for r in recent
        ],
    }
