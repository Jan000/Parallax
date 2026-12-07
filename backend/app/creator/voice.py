"""Sprechstimme für animierte Videos: Piper (lokale Neuronalstimme, CPU) mit Wortzeiten.

- Stimmen liegen im Volume `models` unter /models/piper und werden beim ersten Gebrauch geladen (Hugging Face,
  rhasspy/piper-voices). Danach wird das Modell einmalig um die Phonem-Ausrichtung ergänzt (onnx), damit
  die Untertitel Wort für Wort mitlaufen.
- Gesprochen wird der sprechgerechte Text (`speech.text.clean`: Abkürzungen, %, € …), angezeigt der geschriebene.
  Die Wortzeiten werden über die Phonemzahl je geschriebenem Wort auf die Ausrichtung des Satzes umgelegt.
- Ohne Stimme (`voice=None`) werden die Zeiten aus dem Sprechtempo geschätzt (wie der Ablaufplan).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.speech.text import clean

log = logging.getLogger("parallax.creator.voice")

VOICE_DIR = Path("/models/piper")
BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/de/de_DE"
VOICES = {  # Kurzname → (Modell, Pfad im Katalog, Anzeige)
    "thorsten": ("de_DE-thorsten-high", "thorsten/high", "Thorsten (männlich, hohe Qualität)"),
    "kerstin": ("de_DE-kerstin-low", "kerstin/low", "Kerstin (weiblich)"),
}
DEFAULT_VOICE = "thorsten"
SR_OUT = 22050
LEAD_IN = 0.35  # Stille vor dem ersten Wort
SENTENCE_PAUSE = 0.22
PART_PAUSE = 0.45
WORDS_PER_SECOND = 2.4  # wie generate.WORDS_PER_SECOND (Schätzung ohne Stimme)
_PUNCT = set(",.;:!?…–—-\"'„“”()[]")
_SKIP = {" ", "^", "$", "_"}


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Part:
    key: str  # hook | seg0 … | outro
    text: str
    card: int | None
    start: float = 0.0
    end: float = 0.0
    words: list[Word] = field(default_factory=list)


def model_path(name: str) -> Path:
    model, _, _ = VOICES.get(name) or VOICES[DEFAULT_VOICE]
    return VOICE_DIR / f"{model}.onnx"


def ensure_voice(name: str) -> Path:
    """Stimme bei Bedarf herunterladen und um die Ausrichtung ergänzen; liefert den Modellpfad."""
    import httpx

    model, sub, _ = VOICES.get(name) or VOICES[DEFAULT_VOICE]
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    onnx_path = VOICE_DIR / f"{model}.onnx"
    for ext in (".onnx.json", ".onnx"):
        dest = VOICE_DIR / f"{model}{ext}"
        if dest.exists() and dest.stat().st_size > 0:
            continue
        tmp = dest.with_suffix(dest.suffix + ".part")
        log.info("lade Stimme %s%s", model, ext)
        with httpx.stream("GET", f"{BASE_URL}/{sub}/{model}{ext}?download=true", follow_redirects=True, timeout=120) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        tmp.rename(dest)
    marker = VOICE_DIR / f"{model}.aligned"
    if not marker.exists():
        _patch_alignment(onnx_path)
        marker.touch()
    return onnx_path


def _patch_alignment(path: Path) -> None:
    import onnx
    from piper_tts.patch_voice_with_alignment import add_alignment_output

    m = onnx.load(str(path))
    try:
        add_alignment_output(m)
    except ValueError as e:  # schon ergänzt
        log.info("Ausrichtung: %s", e)
        return
    tmp = path.with_suffix(".tmp")
    onnx.save(m, str(tmp))
    tmp.rename(path)


@lru_cache(maxsize=1)
def _voice(name: str):
    from piper_tts import PiperVoice

    return PiperVoice.load(str(ensure_voice(name)))


# ---------------------------------------------------------------- Text zerlegen
# Punkt ohne Satzende: Ordnungszahlen („am 6. Dezember“) und Abkürzungen
_NO_END = re.compile(r"(?:^|\s)(?:\d{1,2}\.|[a-zA-Z]\.|Dr\.|Prof\.|Nr\.|bzw\.|ca\.|St\.|vgl\.|ggf\.|Mio\.|Mrd\.|Tsd\.|Abs\.|Art\.|evtl\.|inkl\.|usw\.|etc\.)$")


def sentence_end(word: str, before: str = "") -> bool:
    """Endet mit diesem Wort ein Satz? (nicht bei Ordnungszahlen und Abkürzungen)"""
    if not word.endswith((".", "!", "?", ":", "…")):
        return False
    return not (word.endswith(".") and _NO_END.search((before + " " + word).strip()))


def split_sentences(text: str) -> list[str]:
    """Geschriebenen Text in Sätze teilen (an . ! ? gefolgt von Leerzeichen und Großbuchstabe/Ziffer/Anführung)."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t:
        return []
    out: list[str] = []
    for piece in re.split(r"(?<=[.!?…])\s+(?=[A-ZÄÖÜ0-9„\"(])", t):  # Doppelpunkt: Pause macht Piper selbst
        if out and not sentence_end(out[-1].split()[-1], " ".join(out[-1].split()[-3:-1])):
            out[-1] += " " + piece
        else:
            out.append(piece)
    return [p.strip() for p in out if p.strip()]


def _phoneme_weights(voice, words: list[str]) -> list[int]:
    out = []
    for w in words:
        spoken = clean(w).strip()
        if not spoken or all(ch in _PUNCT for ch in spoken):
            out.append(0)
            continue
        try:
            ph = [p for sent in voice.phonemize(spoken) for p in sent if p not in _SKIP and p not in _PUNCT]
        except Exception:  # noqa: BLE001 – Gewicht notfalls aus der Länge
            ph = list(spoken)
        out.append(max(1, len(ph)))
    return out


def _word_times(words: list[str], weights: list[int], spans: list[tuple[float, float]], t0: float, dur: float) -> list[Word]:
    """Geschriebene Wörter auf die Phonem-Zeitspannen des Satzes umlegen (relativ zu t0)."""
    total = sum(weights)
    if not spans or total == 0:
        return _even(words, t0, t0 + dur)
    n = len(spans)
    res, cum = [], 0
    for w, k in zip(words, weights, strict=True):
        a = min(n - 1, round(cum * n / total))
        cum += k
        b = max(a, min(n - 1, round(cum * n / total) - 1))
        if k == 0:
            s = spans[a][0]
            res.append(Word(w, t0 + s, t0 + s))
        else:
            res.append(Word(w, t0 + spans[a][0], t0 + spans[b][1]))
    return res


def _even(words: list[str], start: float, end: float) -> list[Word]:
    """Wörter nach Zeichenzahl gleichmäßig verteilen."""
    lens = [max(1, len(w)) for w in words]
    total, t, res = sum(lens), start, []
    for w, n in zip(words, lens, strict=True):
        d = (end - start) * n / total
        res.append(Word(w, t, t + d))
        t += d
    return res


def card_for_segments(result: dict) -> list[int | None]:
    """Karte je Segment (1-basiert): wie zugeordnet; Karten ohne Segment kommen zum Segment ohne Karte mit den
    meisten gemeinsamen Quellen (mindestens eine), damit jede Karte im Video erscheint – außer die Zuordnung wurde
    im Videoskript selbst festgelegt (`video_cards_manual`)."""
    cards_ = result.get("cards") or []
    segs = result.get("segments") or []
    res = [s.get("card") if isinstance(s.get("card"), int) and 1 <= s.get("card") <= len(cards_) else None for s in segs]
    if result.get("video_cards_manual"):  # im Videoskript selbst zugeordnet: nichts ergänzen
        return res
    for n, c in enumerate(cards_, 1):
        if n in res:
            continue
        refs = set(c.get("refs") or [])
        best = max(((len(refs & set(segs[i].get("refs") or [])), -i) for i in range(len(segs)) if res[i] is None), default=(0, 0))
        if best[0] > 0:
            res[-best[1]] = n
    return res


def parts_of(result: dict) -> list[Part]:
    """Sprechabschnitte wie im Ablaufplan: Einstieg, Segmente (mit Karte), Schluss."""
    rows = [Part("hook", result.get("hook", ""), None)]
    for i, (s, c) in enumerate(zip(result.get("segments") or [], card_for_segments(result), strict=True)):
        rows.append(Part(f"seg{i}", s.get("text", ""), c))
    rows.append(Part("outro", result.get("outro", ""), None))
    return [p for p in rows if p.text.strip()]


# ---------------------------------------------------------------- Synthese
def synthesize(result: dict, voice: str | None, speed: float = 1.0, on_progress=None) -> tuple[list[Part], np.ndarray | None, float]:
    """→ (Abschnitte mit Wortzeiten, Audio als int16-Mono mit SR_OUT oder None, Gesamtdauer in s)."""
    parts = parts_of(result)
    if not voice:
        t = LEAD_IN
        for p in parts:
            words = p.text.split()
            dur = len(words) / WORDS_PER_SECOND
            p.start, p.end, p.words = t, t + dur, _even(words, t, t + dur)
            t = p.end + PART_PAUSE
        return parts, None, t

    from piper_tts import SynthesisConfig

    v = _voice(voice)
    sr = v.config.sample_rate
    cfg = SynthesisConfig(length_scale=1.0 / max(0.7, min(1.4, speed)))
    chunks: list[np.ndarray] = [np.zeros(int(LEAD_IN * sr), dtype=np.float32)]
    t = LEAD_IN
    sentences_total = sum(len(split_sentences(p.text)) for p in parts) or 1
    done = 0
    for p in parts:
        p.start = t
        for sent in split_sentences(p.text):
            spoken = clean(sent)
            audio, spans = [], []
            offset = 0
            for ch in v.synthesize(spoken, cfg, include_alignments=True):
                arr = ch.audio_float_array.astype(np.float32)
                if ch.phoneme_alignments:
                    pos = offset
                    for al in ch.phoneme_alignments:
                        n = int(al.num_samples)
                        if al.phoneme not in _SKIP and al.phoneme not in _PUNCT:
                            spans.append((pos / sr, (pos + n) / sr))
                        pos += n
                offset += len(arr)
                audio.append(arr)
            a = np.concatenate(audio) if audio else np.zeros(0, dtype=np.float32)
            dur = len(a) / sr
            words = sent.split()
            p.words += _word_times(words, _phoneme_weights(v, words), spans, t, dur)
            chunks += [a, np.zeros(int(SENTENCE_PAUSE * sr), dtype=np.float32)]
            t += dur + SENTENCE_PAUSE
            done += 1
            if on_progress:
                on_progress(done / sentences_total)
        p.end = t - SENTENCE_PAUSE
        chunks.append(np.zeros(int((PART_PAUSE - SENTENCE_PAUSE) * sr), dtype=np.float32))
        t += PART_PAUSE - SENTENCE_PAUSE
    audio = np.concatenate(chunks)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 0:
        audio = audio * (0.89 / peak)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    return parts, pcm if sr == SR_OUT else _resample(pcm, sr), t


def _resample(pcm: np.ndarray, sr: int) -> np.ndarray:
    x = np.arange(len(pcm)) / sr
    xs = np.arange(int(len(pcm) * SR_OUT / sr)) / SR_OUT
    return np.interp(xs, x, pcm.astype(np.float32)).astype(np.int16)


def write_wav(path: Path, pcm: np.ndarray, seconds: float) -> None:
    """Mono-WAV schreiben, auf die Videolänge mit Stille aufgefüllt."""
    import wave

    n = int(seconds * SR_OUT)
    if len(pcm) < n:
        pcm = np.concatenate([pcm, np.zeros(n - len(pcm), dtype=np.int16)])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR_OUT)
        w.writeframes(pcm.tobytes())
