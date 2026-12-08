"""Animiertes Erklärvideo aus einem Creator-Ergebnis – lokal mit Skia + ffmpeg, 30 fps.

Formate (FORMATS): 9:16 (TikTok, Reels, Shorts; Text außerhalb der Bedienelemente), 4:5 (Instagram-Feed),
1:1 (quadratisch) und 16:9 (YouTube, Präsentationen). Die Gestaltung skaliert mit dem Format (Geo.s).

Ablauf (Job `render_creator_video`, Queue `media`):
1. Sprechstimme mit Wortzeiten (`voice.synthesize`, Piper) oder ohne Stimme mit geschätzten Zeiten.
2. Szenen aus dem Ablaufplan: Einstieg → Titelszene, Segment mit Faktenkarte → Kartenszene (Status, Kernwert zählt
   hoch, Balken wachsen, Aussage, Quelle), Segment ohne Karte → große Wort-für-Wort-Untertitel (bei einer
   Behauptungsprüfung beim ersten Mal die Urteilsszene), Schluss → offene Punkte und Quellen.
3. Bild für Bild rendern (Skia, Vektorgrafik mit Kantenglättung) und direkt an ffmpeg (H.264 + AAC) weiterreichen.

Inhalte kommen ausschließlich aus dem Ergebnis (Texte, Karten, Quellen aus der DB); das Video fügt nichts hinzu.
Text wird nie mitten im Wort abgeschnitten: Er wird kleiner gesetzt, gekürzte Listen enden mit „u. a.“.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.creator import cards
from app.creator import generate as G
from app.creator.voice import PART_PAUSE, Part, Word, sentence_end, synthesize, write_wav

log = logging.getLogger("parallax.creator.video")

FPS = 30
VIDEO_DIR = Path("/data/media/creator")
WORK_DIR = Path("/data/media/work")
END_HOLD = 2.2  # Abschlussszene steht nach dem letzten Wort noch so lange
END_HOLD_VERDICT = 2.5  # zusätzlich, wenn das Urteil den Schluss belegt und die Abschlussszene erst danach kommt
STORY_MIN_SHOT = 1.6  # Storyboard: kürzeste Einstellung in Sekunden
STORY_COVER_MIN = 2.2  # Titelszene steht mindestens so lange
CHAPTER_MIN = 2.6  # Kapiteltafel (lange Videos) steht mindestens so lange
STORY_TRANSITION = 0.5  # Dauer eines Übergangs
TRANSITIONS = ("push", "zoom", "wipe", "fade", "iris", "slide", "split")
RENDER_VERSION = 4  # bei Änderungen am Aussehen erhöhen → vorhandene Videos gelten als veraltet
NBSP = " "


@dataclass(frozen=True)
class Geo:
    """Bildgeometrie eines Formats: Ränder (Schutzzonen), Skalierung der Gestaltung, maximale Textbreite."""

    key: str
    w: int
    h: int
    l: int  # noqa: E741
    t: int
    r: int
    b: int
    s: float
    max_cw: int = 10_000

    @property
    def cw(self) -> float:
        return min(self.w - self.l - self.r, self.max_cw)

    @property
    def x0(self) -> float:  # Textspalte (bei 16:9 mittig begrenzt)
        free = self.w - self.l - self.r
        return self.l + (free - self.cw) / 2

    @property
    def x1(self) -> float:
        return self.x0 + self.cw

    def u(self, v: float) -> float:
        return v * self.s

    @property
    def header_y(self) -> float:
        return self.t + self.u(30)

    @property
    def ct(self) -> float:  # Oberkante des Inhalts
        return self.t + self.u(110)

    @property
    def sub_h(self) -> float:  # zwei Untertitelzeilen mit Fläche
        return 2 * self.u(54) * 1.25 + self.u(30)

    @property
    def sub_top(self) -> float:
        return self.h - self.b - self.sub_h

    @property
    def cb(self) -> float:  # Unterkante des Inhalts (über den Untertiteln)
        return self.sub_top - self.u(50)


FORMATS: dict[str, Geo] = {
    "9x16": Geo("9x16", 1080, 1920, 80, 250, 170, 450, 1.0),
    "4x5": Geo("4x5", 1080, 1350, 72, 56, 72, 56, 0.86),
    "1x1": Geo("1x1", 1080, 1080, 64, 44, 64, 44, 0.76),
    "16x9": Geo("16x9", 1920, 1080, 120, 44, 120, 44, 0.8, max_cw=1480),
}
FORMAT_LABELS = {"9x16": "9:16 (TikTok, Reels, Shorts)", "4x5": "4:5 (Instagram-Feed)", "1x1": "1:1 (quadratisch)",
                 "16x9": "16:9 (YouTube)"}


# ---------------------------------------------------------------- Hilfen
def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return a if x < a else b if x > b else x


def prog(t: float, start: float, dur: float) -> float:
    return clamp((t - start) / dur) if dur > 0 else float(t >= start)


def ease_out(x: float) -> float:
    return 1 - (1 - x) ** 3


def ease_in_out(x: float) -> float:
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def ease_back(x: float, s: float = 1.7) -> float:
    x -= 1
    return 1 + (s + 1) * x ** 3 + s * x ** 2


def content_hash(result: dict, profile: cards.Profile, voice: str | None, speed: float, fmt: str = "9x16", story: bool = False) -> str:
    """Fingerabdruck aller Inhalte, die im Video erscheinen (veraltet, sobald sich einer ändert)."""
    keys = ("title", "hook", "segments", "outro", "cards", "open_points", "verdict", "stand", "sources", "video_cards_manual", "chapters")
    data = {k: result.get(k) for k in keys}
    if story:
        data["_story"] = [(result.get("storyboard") or {}).get("beats"), ((result.get("check") or {}).get("beats"))]
    data["_p"] = [profile.handle, list(profile.accent), voice or "", round(speed, 2), fmt, RENDER_VERSION, story]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def nb(text: str) -> str:
    """Zahl und Einheit nicht trennen („69,2 %“, „24,7 Prozent“, „5 €“)."""
    return re.sub(r"(\d) (?=(?:%|‰|€|\$|Prozent\b|Euro\b|Dollar\b))", r"\1" + NBSP, text or "")


complete_sentences = G.complete_sentences


class Fonts:
    def __init__(self, scale: float = 1.0) -> None:
        import skia

        self.skia = skia
        self.scale = scale
        self.faces = {k: skia.Typeface.MakeFromFile(p) for k, p in
                      {"regular": cards.FONT, "bold": cards.BOLD, "semi": cards.SEMI, "display": cards.DISPLAY}.items()}
        self._cache: dict = {}

    def get(self, face: str, size: float):
        """Schrift in Gestaltungsgröße (wird mit dem Format skaliert)."""
        key = (face, round(size * self.scale, 1))
        f = self._cache.get(key)
        if f is None:
            f = self.skia.Font(self.faces[face], key[1])
            f.setSubpixel(True)
            f.setEdging(self.skia.Font.Edging.kAntiAlias)
            self._cache[key] = f
        return f


def tokens(text: str) -> list[str]:
    return [t for t in nb(text).split(" ") if t]


def _greedy(font, toks: list[str], width: float) -> list[list[str]]:
    lines: list[list[str]] = []
    cur: list[str] = []
    for w in toks:
        if cur and font.measureText(" ".join(cur + [w])) > width:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def wrap(font, text: str, width: float, balanced: bool = True) -> list[list[str]]:
    """Zeilenumbruch nach Pixelbreite. Kurze Texte (bis 3 Zeilen) ausgeglichen: gleiche Zeilenzahl, möglichst gleich
    lange Zeilen; längere Absätze bündig gefüllt, aber nie ein einzelnes Wort allein in der letzten Zeile."""
    toks = tokens(text)
    lines = _greedy(font, toks, width)
    if not balanced or len(lines) < 2:
        return lines
    if len(lines) > 3:
        if len(lines[-1]) == 1 and len(lines[-2]) > 2:
            lines[-1].insert(0, lines[-2].pop())
        return lines
    lo, hi = width * 0.4, width
    for _ in range(12):
        mid = (lo + hi) / 2
        if len(_greedy(font, toks, mid)) <= len(lines):
            hi = mid
        else:
            lo = mid
    return _greedy(font, toks, hi)


def fit(fonts: Fonts, face: str, text: str, width: float, max_h: float, sizes, lh: float = 1.18):
    """Größte Schrift, mit der der Text in die Fläche passt → (Font, Zeilen, Zeilenhöhe).
    Passt er auch klein nicht, werden ganze Sätze vom Ende weggelassen (nie mitten im Wort)."""
    for size in sizes:
        f = fonts.get(face, size)
        lines = wrap(f, text, width)
        if len(lines) * f.getSize() * lh <= max_h and all(f.measureText(" ".join(ln)) <= width + 0.5 for ln in lines):
            return f, lines, f.getSize() * lh
    f = fonts.get(face, sizes[-1])
    sents = re.split(r"(?<=[.!?…])\s+", text.strip())
    while len(sents) > 1:
        sents.pop()
        cand = " ".join(sents)
        lines = wrap(f, cand, width)
        if len(lines) * f.getSize() * lh <= max_h:
            return f, lines, f.getSize() * lh
    lines = wrap(f, text, width)
    keep = max(1, int(max_h // (f.getSize() * lh)))
    if len(lines) > keep:
        lines = lines[:keep]
        lines[-1] = lines[-1] + ["…"]
    return f, lines, f.getSize() * lh


def name_list(font, names: list[str], width: float, max_lines: int, prefix: str = "", sep: str = " · ") -> list[str]:
    """Namen in höchstens max_lines Zeilen; passen nicht alle, endet die Liste mit „u. a.“ statt abgeschnitten."""
    for n in range(len(names), 0, -1):
        txt = prefix + sep.join(nm.replace(" ", NBSP) for nm in names[:n]) + (" u. a." if n < len(names) else "")
        lines = wrap(font, txt, width, balanced=False)
        if len(lines) <= max_lines and all(font.measureText(" ".join(ln)) <= width + 0.5 for ln in lines):
            return [" ".join(ln) for ln in lines]
    return [prefix + names[0]] if names else []


@dataclass
class Placed:
    word: str
    x: float
    y: float  # Grundlinie
    w: float
    i: int  # laufende Nummer (Staffelung)


def place(font, lines: list[list[str]], x: float, y: float, lh: float, width: float | None = None, center: bool = False) -> list[Placed]:
    space = font.measureText(" ")
    out, i = [], 0
    for n, ln in enumerate(lines):
        total = sum(font.measureText(w) for w in ln) + space * (len(ln) - 1)
        cx = x + ((width - total) / 2 if center and width else 0)
        for w in ln:
            ww = font.measureText(w)
            out.append(Placed(w, cx, y + n * lh, ww, i))
            cx += ww + space
            i += 1
    return out


# ---------------------------------------------------------------- Zählende Zahlen
_NUM = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?")


def count_parts(big: str) -> tuple[str, float, int, bool, str] | None:
    """Erste Zahl im Kernwert → (davor, Wert, Nachkommastellen, Tausenderpunkte, danach); Jahreszahlen zählen nicht."""
    m = _NUM.search(big or "")
    if not m:
        return None
    raw = m.group(0)
    if re.fullmatch(r"(19|20)\d\d", raw):
        return None
    dec = len(raw.split(",")[1]) if "," in raw else 0
    val = float(raw.replace(".", "").replace(",", "."))
    return big[: m.start()], val, dec, "." in raw, big[m.end():]


claim_text = G.claim_text


def fmt_num(v: float, dec: int, thousands: bool) -> str:
    s = f"{v:,.{dec}f}" if thousands else f"{v:.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- Untertitel-Blöcke
@dataclass
class Cue:
    words: list[Word]
    start: float
    end: float
    lines: list[list[int]] = field(default_factory=list)  # Wortindizes je Zeile


def _sentences(words: list[Word]) -> list[list[Word]]:
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        if sentence_end(w.text, " ".join(x.text for x in words[max(0, i - 2):i])):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _split_balanced(f, words: list[Word], width: float, max_lines: int, min_words: int = 3) -> list[list[Word]]:
    """Satz in möglichst wenige, gleich große Blöcke teilen, die je in max_lines Zeilen passen; bevorzugt nach Komma,
    nie ein einzelnes Wort allein (sofern der Satz länger ist)."""
    n = len(words)

    def fits(a: int, b: int) -> bool:
        return len(wrap(f, " ".join(w.text for w in words[a:b]), width, balanced=False)) <= max_lines

    if fits(0, n):
        return [words]
    mw = min(min_words, max(1, n // 2))
    for k in range(2, n + 1):
        target = sum(len(w.text) + 1 for w in words) / k
        best: dict[tuple[int, int], tuple[float, list[int]]] = {(0, 0): (0.0, [])}
        for j in range(1, k + 1):
            for b in range(mw * j, n + 1):
                if j == k and b != n:
                    continue
                cand = None
                for a in range(mw * (j - 1), b - mw + 1):
                    prev = best.get((j - 1, a))
                    if prev is None or not fits(a, b):
                        continue
                    ln = sum(len(w.text) + 1 for w in words[a:b])
                    cost = prev[0] + (ln - target) ** 2 - (40 if words[b - 1].text.endswith((",", ";", ":", "–")) and b < n else 0)
                    if cand is None or cost < cand[0]:
                        cand = (cost, prev[1] + [b])
                if cand:
                    best[(j, b)] = cand
        if (k, n) in best:
            cuts, out, a = best[(k, n)][1], [], 0
            for b in cuts:
                out.append(words[a:b])
                a = b
            return out
    return [words]


def build_cues(fonts: Fonts, parts: list[Part], face: str, size: float, width: float, max_lines: int) -> dict[str, list[Cue]]:
    """Wörter je Abschnitt zu Untertitel-Blöcken: je Satz ausgeglichen geteilt, sehr kurze Sätze mit dem Nachbarn
    zusammengefasst, wenn beides zusammen passt."""
    f = fonts.get(face, size)
    res: dict[str, list[Cue]] = {}
    for p in parts:
        groups: list[list[Word]] = []
        for sent in _sentences(p.words):
            chunks = _split_balanced(f, sent, width, max_lines)
            for ch in chunks:
                if groups and (len(ch) <= 2 or len(groups[-1]) <= 2) and \
                        len(wrap(f, " ".join(w.text for w in groups[-1] + ch), width, balanced=False)) <= max_lines:
                    groups[-1] = groups[-1] + ch
                else:
                    groups.append(ch)
        out = []
        for k, ws in enumerate(groups):
            end = groups[k + 1][0].start if k + 1 < len(groups) else p.end + 0.3
            cue = Cue(ws, ws[0].start, max(end, ws[-1].end))
            idx, lines = 0, []
            for ln in wrap(f, " ".join(x.text for x in ws), width):
                cnt = sum(len(tok.split(NBSP)) for tok in ln)  # „69,2 %“ = zwei Wörter, ein Token
                lines.append(list(range(idx, idx + cnt)))
                idx += cnt
            cue.lines = lines
            out.append(cue)
        res[p.key] = out
    return res


# ---------------------------------------------------------------- Zeichnen
class Painter:
    def __init__(self, canvas, fonts: Fonts, accent: tuple[int, int, int]) -> None:
        import skia

        self.skia = skia
        self.c = canvas
        self.fonts = fonts
        self.accent = accent
        self.paint = skia.Paint(AntiAlias=True)

    def color(self, rgb, a: float = 1.0) -> int:
        return self.skia.ColorSetARGB(int(clamp(a) * 255), *rgb)

    def text(self, s: str, x: float, y: float, font, rgb, a: float = 1.0) -> None:
        if a <= 0.003 or not s:
            return
        self.paint.setColor(self.color(rgb, a))
        self.c.drawString(s, x, y, font, self.paint)

    def rrect(self, x: float, y: float, w: float, h: float, r: float, rgb, a: float = 1.0, stroke: float = 0) -> None:
        if a <= 0.003 or w <= 0 or h <= 0:
            return
        p = self.skia.Paint(AntiAlias=True, Color=self.color(rgb, a))
        if stroke:
            p.setStyle(self.skia.Paint.kStroke_Style)
            p.setStrokeWidth(stroke)
        self.c.drawRRect(self.skia.RRect.MakeRectXY(self.skia.Rect.MakeXYWH(x, y, w, h), r, r), p)

    def word(self, pw: Placed, font, rgb, a: float, dy: float = 0.0, scale: float = 1.0) -> None:
        if a <= 0.003:
            return
        if scale == 1.0:
            self.text(pw.word, pw.x, pw.y + dy, font, rgb, a)
            return
        cx, cy = pw.x + pw.w / 2, pw.y + dy - font.getSize() * 0.35
        self.c.save()
        self.c.translate(cx, cy)
        self.c.scale(scale, scale)
        self.text(pw.word, -pw.w / 2, font.getSize() * 0.35, font, rgb, a)
        self.c.restore()

    def chip(self, label: str, x: float, y: float, bg, fg, size: float, a: float = 1.0, scale: float = 1.0) -> float:
        """Etikett mit Hintergrund; y = Oberkante, size in Gestaltungsgröße. → Höhe."""
        f = self.fonts.get("bold", size)
        fs = f.getSize()
        tw = f.measureText(label)
        pad_x, h = fs * 0.6, fs * 1.65
        self.c.save()
        self.c.translate(x, y + h / 2)
        self.c.scale(scale, scale)
        self.rrect(0, -h / 2, tw + 2 * pad_x, h, h / 2, bg, a)
        self.text(label, pad_x, fs * 0.36, f, fg, a)
        self.c.restore()
        return h


# ---------------------------------------------------------------- Szenen
@dataclass
class Scene:
    kind: str  # cover | fact | caption | verdict | end
    start: float
    end: float
    part_keys: list[str]
    data: dict = field(default_factory=dict)
    subtitles: bool = True


class Video:
    def __init__(self, result: dict, profile: cards.Profile, parts: list[Part], total: float, fmt: str = "9x16",
                 storyboard: list[dict] | None = None) -> None:
        self.g = FORMATS.get(fmt) or FORMATS["9x16"]
        self.W, self.H = self.g.w, self.g.h
        self.r = result
        self.profile = profile
        self.accent = profile.accent
        self.parts = parts
        self.speech_end = total
        self.story = bool(storyboard)
        self.fonts = Fonts(self.g.s)
        self.stand = G._de_iso(result.get("stand"))
        self.slides = G.deck(result)
        if self.story:
            self.scenes = self._story_scenes(storyboard)
        else:
            self.duration = total + END_HOLD + (END_HOLD_VERDICT if self._verdict_at_end() else 0.0)
            self.scenes = self._scenes()
        self.sub_cues = build_cues(self.fonts, parts, "bold", 54, self.g.cw, 2)
        self.big_cues = build_cues(self.fonts, parts, "display", 84, self.g.cw, 4 if self.g.h > self.g.w else 3)
        self._layout_cache: dict = {}

    # ---- Aufbau
    def _verdict_at_end(self) -> bool:
        """Urteil und keine Szene ohne Karte davor → Urteil zum Schluss, Abschlussszene steht länger."""
        if not self.r.get("verdict"):
            return False
        return all(p.card is not None for p in self.parts if p.key.startswith("seg"))

    def _scenes(self) -> list[Scene]:
        facts = {sl["card"]: sl for sl in self.slides if sl["type"] == "fact"}
        verdict = next((sl for sl in self.slides if sl["type"] == "verdict"), None)
        cover = self.slides[0]
        scenes: list[Scene] = []
        for p in self.parts:
            ch = self._chapter_at(p.key)
            if ch is not None and p.end - p.start > CHAPTER_MIN + 1.0:
                scenes.append(Scene("chapter", p.start, p.start + CHAPTER_MIN, [p.key], ch))
                p_start = p.start + CHAPTER_MIN
            else:
                p_start = p.start
            if p.key == "hook":
                sc = Scene("cover", p.start, p.end, [p.key], cover)
            elif p.key == "outro" and verdict is not None:
                # Urteil nicht schon bei einem Segment ohne Karte gezeigt: zum Schluss, danach die Abschlussszene
                scenes.append(Scene("verdict", p.start, p.end, [p.key], verdict))
                verdict = None
                sc = Scene("end", p.end + PART_PAUSE, p.end + PART_PAUSE, [], {})
            elif p.key == "outro":
                sc = Scene("end", p.start, p.end, [p.key], {})
            elif p.card is not None and (p.card - 1) in facts:
                if scenes and scenes[-1].kind == "fact" and scenes[-1].data.get("card") == p.card - 1:
                    scenes[-1].part_keys.append(p.key)
                    scenes[-1].end = p.end
                    continue
                sc = Scene("fact", p_start, p.end, [p.key], facts[p.card - 1])
            elif verdict is not None:
                sc = Scene("verdict", p_start, p.end, [p.key], verdict)
                verdict = None
            else:
                if scenes and scenes[-1].kind == "caption":
                    scenes[-1].part_keys.append(p.key)
                    scenes[-1].end = p.end
                    continue
                sc = Scene("caption", p_start, p.end, [p.key], subtitles=False)
            scenes.append(sc)
        if not scenes:
            scenes.append(Scene("end", 0, 0, [], {}))
        # Szenen schließen lückenlos aneinander: Wechsel in der Pause zwischen den Abschnitten
        starts = [sc.start for sc in scenes]
        for k, sc in enumerate(scenes):
            sc.start = 0.0 if k == 0 else starts[k] - PART_PAUSE / 2
            sc.end = starts[k + 1] - PART_PAUSE / 2 if k + 1 < len(scenes) else self.duration
        return scenes

    def _chapter_at(self, key: str) -> dict | None:
        """Beginnt mit diesem Abschnitt ein neues Kapitel (lange Videos)? → Daten der Kapiteltafel."""
        chs = self.r.get("chapters") or []
        if len(chs) < 2 or not key.startswith("seg"):
            return None
        segs = self.r.get("segments") or []
        i = int(key[3:])
        c = segs[i].get("chapter") if i < len(segs) else None
        if not isinstance(c, int) or c >= len(chs) or (i > 0 and segs[i - 1].get("chapter") == c):
            return None
        return {"n": c + 1, "total": len(chs), "title": chs[c].get("title", ""), "question": chs[c].get("question", "")}

    def _story_scenes(self, beats: list[dict]) -> list[Scene]:
        """Storyboard-Modus: je Abschnitt eine Grundeinstellung (Titel, Karte, große Untertitel oder Abschluss), dazu die
        Bausteine ab ihrem Ankerwort. Mindestens STORY_MIN_SHOT Sekunden je Einstellung; Bausteine mit nicht belegter
        Aussage (Belegprüfung) entfallen."""
        facts = {sl["card"]: sl for sl in self.slides if sl["type"] == "fact"}
        verdict = next((sl for sl in self.slides if sl["type"] == "verdict"), None)
        checks = ((self.r.get("check") or {}).get("beats")) or []
        by_part: dict[str, list[tuple[int, dict]]] = {}
        for i, b in enumerate(beats):
            ck = checks[i] if i < len(checks) else None
            if ck and ck.get("verdict") in ("nicht_belegt", "widerspricht"):
                continue
            by_part.setdefault(b["part"], []).append((i, b))
        shots: list[Scene] = []

        def add(sc: Scene, beat: bool = False) -> None:
            """Einstellung anfügen. Grundeinstellungen (Karte, große Untertitel) weichen Bausteinen, die kurz danach
            kommen; zwei Bausteine zu dicht hintereinander → der spätere rückt nach (passt er nicht mehr, entfällt er)."""
            sc.data = dict(sc.data)
            sc.data["_auto"] = not beat
            if not shots:
                shots.append(sc)
                return
            prev = shots[-1]
            if prev.kind in ("cover", "chapter"):
                least = STORY_COVER_MIN if prev.kind == "cover" else CHAPTER_MIN
                if sc.start - prev.start >= least:
                    shots.append(sc)
                elif (beat or prev.kind == "chapter") and prev.start + least < sc.end - 1.2:
                    sc.start = prev.start + least
                    shots.append(sc)
                return
            if sc.start - prev.start >= STORY_MIN_SHOT:
                shots.append(sc)
            elif beat and prev.data.get("_auto"):
                sc.start = prev.start  # Baustein ersetzt die Grundeinstellung
                shots[-1] = sc
            elif beat and prev.start + STORY_MIN_SHOT < sc.end - 1.2:
                sc.start = prev.start + STORY_MIN_SHOT
                shots.append(sc)

        verdict_used = any(b.get("block") == "verdict" for b in beats)
        end_after = False
        for p in self.parts:
            own = sorted(by_part.get(p.key, []), key=lambda x: x[1].get("word", 0))
            first_at_zero = own and own[0][1].get("word", 0) == 0 and p.key != "hook"
            ch = self._chapter_at(p.key)
            if ch is not None:
                add(Scene("chapter", p.start, p.end, [p.key], {**ch, "_transition": "wipe"}), beat=True)
            if p.key == "hook":
                add(Scene("cover", p.start, p.end, [p.key], self.slides[0]))
            elif not first_at_zero:
                if p.key == "outro":
                    if verdict is not None and not verdict_used:
                        add(Scene("verdict", p.start, p.end, [p.key], verdict))
                        verdict_used, end_after = True, True
                    elif own:
                        add(Scene("caption", p.start, p.end, [p.key], subtitles=False))
                        end_after = True
                    else:
                        add(Scene("end", p.start, p.end, [p.key], {}))
                elif p.card is not None and (p.card - 1) in facts:
                    add(Scene("fact", p.start, p.end, [p.key], facts[p.card - 1]))
                else:
                    add(Scene("caption", p.start, p.end, [p.key], subtitles=False))
            for i, b in own:
                w = p.words[min(b.get("word", 0), len(p.words) - 1)] if p.words else None
                start = max(p.start, (w.start if w else p.start) - 0.2)
                blk = b.get("block")
                if blk == "card" and (b.get("card", 0) - 1) in facts:
                    if shots and shots[-1].kind == "fact" and shots[-1].data.get("card") == b["card"] - 1:
                        continue  # dieselbe Karte steht schon
                    sc = Scene("fact", start, p.end, [p.key], facts[b["card"] - 1])
                elif blk == "verdict" and verdict is not None:
                    sc = Scene("verdict", start, p.end, [p.key], verdict)
                else:
                    sc = Scene("beat", start, p.end, [p.key], {**b, "_i": i})
                sc.data = dict(sc.data)
                sc.data["_transition"] = b.get("transition", "auto")
                add(sc, beat=True)
                if p.key == "outro":
                    end_after = True
        if end_after:
            shots.append(Scene("end", self.speech_end + 0.1, self.speech_end + 0.1, [], {}))
        self.duration = self.speech_end + END_HOLD + (END_HOLD_VERDICT if end_after else 0.0)
        for k, sc in enumerate(shots):
            sc.start = 0.0 if k == 0 else sc.start
            sc.end = shots[k + 1].start if k + 1 < len(shots) else self.duration
            if sc.kind == "beat":
                sc.data["_dur"] = sc.end - sc.start  # für Kamerafahrten über die ganze Einstellung (Fotos)
        return shots

    def scene_at(self, t: float) -> tuple[int, Scene]:
        for k, sc in enumerate(self.scenes):
            if t < sc.end:
                return k, sc
        return len(self.scenes) - 1, self.scenes[-1]

    # ---- Bild
    def frame(self, canvas, t: float) -> None:
        P = Painter(canvas, self.fonts, self.accent)
        k, sc = self.scene_at(t)
        self._background(P, t, (k - 1 + ease_in_out(prog(t, sc.start - 0.1, 0.9))) if k else 0.0)
        if self.story:
            self._story_frame(P, canvas, k, sc, t)
        else:
            local = t - sc.start
            exit_k = ease_in_out(prog(t, sc.end - 0.28, 0.28)) if k + 1 < len(self.scenes) else 0.0
            canvas.save()
            if exit_k > 0:
                canvas.translate(0, -self.g.u(40) * exit_k)
            alpha = 1 - exit_k
            if alpha < 1:
                canvas.saveLayerAlpha(None, int(alpha * 255))
            self._draw_scene(P, sc, local, t)
            if alpha < 1:
                canvas.restore()
            canvas.restore()
        self._header(P, t)
        if sc.subtitles:
            self._subtitles(P, t, sc)
        self._progress(P, t)

    def _draw_scene(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        if sc.kind == "beat":
            from app.creator import blocks

            fn = blocks.DRAW.get(sc.data.get("block"))
            if fn:
                fn(self, P, sc.data, local, t)
        else:
            getattr(self, f"_{sc.kind}")(P, sc, local, t)

    def _story_frame(self, P: Painter, canvas, k: int, sc: Scene, t: float) -> None:
        """Einstellung mit Kamerafahrt (langsames Heranfahren, leichtes Gleiten); beim Wechsel ein Übergang: Schieben,
        Zoom, Wischen, Blende, Iris (Kreis öffnet sich), Schub nach oben oder Teilen (altes Bild bricht auf)."""
        g = self.g
        skia = P.skia

        def shot(s: Scene, extra=None) -> None:
            n = canvas.save()  # extra() kann weitere Ebenen öffnen (saveLayerAlpha) → restoreToCount
            if extra:
                extra()
            if s.kind not in ("cover", "end"):
                e = ease_in_out(prog(t, s.start, max(1.0, s.end - s.start)))
                z = 1.0 + 0.04 * e
                idx = self.scenes.index(s) if s in self.scenes else 0
                dx = g.u(14) * (1 if idx % 2 else -1) * (e - 0.5)
                canvas.translate(g.w / 2 + dx, g.h / 2)
                canvas.scale(z, z)
                canvas.translate(-g.w / 2, -g.h / 2)
            self._draw_scene(P, s, t - s.start, t)
            canvas.restoreToCount(n)

        dur = STORY_TRANSITION
        if k == 0 or t >= sc.start + dur:
            shot(sc)
            return
        prev = self.scenes[k - 1]
        e = ease_in_out(clamp((t - sc.start) / dur))
        kind = self._transition_kind(k, sc)
        if kind == "push":
            shot(prev, lambda: canvas.translate(-g.w * e, 0))
            shot(sc, lambda: canvas.translate(g.w * (1 - e), 0))
            P.rrect(g.w * (1 - e) - g.u(14), 0, g.u(14), g.h, 0, self.accent, 0.9 * math.sin(math.pi * e))
        elif kind == "zoom":
            def out_():
                canvas.translate(g.w / 2, g.h / 2)
                canvas.scale(1 + 0.35 * e, 1 + 0.35 * e)
                canvas.translate(-g.w / 2, -g.h / 2)
                canvas.saveLayerAlpha(None, int(255 * (1 - e)))

            def in_():
                z = 0.8 + 0.2 * e
                canvas.translate(g.w / 2, g.h / 2)
                canvas.scale(z, z)
                canvas.translate(-g.w / 2, -g.h / 2)
                canvas.saveLayerAlpha(None, int(255 * e))
            shot(prev, out_)
            shot(sc, in_)
        elif kind == "wipe":
            shot(prev)
            edge = (g.w + g.h * 0.3) * e
            clip = skia.Path()
            clip.addPoly([skia.Point(0, 0), skia.Point(edge, 0), skia.Point(edge - g.h * 0.3, g.h), skia.Point(0, g.h)], True)
            shot(sc, lambda: canvas.clipPath(clip, doAntiAlias=True))
            canvas.drawLine(edge, 0, edge - g.h * 0.3, g.h, skia.Paint(AntiAlias=True, Color=P.color(self.accent, math.sin(math.pi * e)),
                                                                     StrokeWidth=g.u(12)))
        elif kind == "iris":
            shot(prev, lambda: canvas.saveLayerAlpha(None, int(255 * (1 - 0.6 * e))))
            r = math.hypot(g.w, g.h) / 2 * e
            clip = skia.Path()
            clip.addCircle(g.w / 2, g.h / 2, max(0.5, r))
            shot(sc, lambda: canvas.clipPath(clip, doAntiAlias=True))
            canvas.drawCircle(g.w / 2, g.h / 2, max(0.5, r), skia.Paint(AntiAlias=True, Color=P.color(self.accent, math.sin(math.pi * e)),
                                                                     Style=skia.Paint.kStroke_Style, StrokeWidth=g.u(10)))
        elif kind == "slide":
            def out_():
                canvas.translate(0, -g.h * 0.35 * e)
                canvas.saveLayerAlpha(None, int(255 * (1 - e)))

            def in_():
                canvas.translate(0, g.h * 0.35 * (1 - e))
                canvas.saveLayerAlpha(None, int(255 * clamp(e * 1.6)))
            shot(prev, out_)
            shot(sc, in_)
        elif kind == "split":
            shot(sc, lambda: (canvas.translate(g.w / 2, g.h / 2), canvas.scale(0.9 + 0.1 * e, 0.9 + 0.1 * e), canvas.translate(-g.w / 2, -g.h / 2)))
            for side in (-1, 1):
                def half(side=side):
                    canvas.translate(side * g.w * 0.55 * e, 0)
                    canvas.clipRect(skia.Rect.MakeLTRB(0 if side < 0 else g.w / 2, 0, g.w / 2 if side < 0 else g.w, g.h))
                    canvas.drawPaint(skia.Paint(Color=P.color(cards.BG)))
                shot(prev, half)
                P.rrect(g.w / 2 + side * g.w * 0.55 * e - g.u(5), 0, g.u(10), g.h, 0, self.accent, 1 - e)
        else:
            shot(prev, lambda: canvas.saveLayerAlpha(None, int(255 * (1 - e))))
            shot(sc, lambda: canvas.saveLayerAlpha(None, int(255 * e)))

    def _transition_kind(self, k: int, sc: Scene) -> str:
        """Gewählter Übergang oder passend zum Inhalt: Karte → Zoom, Kernsatz → Schub, Zahlen → Iris, Texte →
        Schieben/Wischen/Teilen im Wechsel. Überblenden nur auf Wunsch (überlagerte Texte wirken unruhig)."""
        kind = sc.data.get("_transition", "auto") if isinstance(sc.data, dict) else "auto"
        if kind in TRANSITIONS:
            return kind
        blk = sc.data.get("block") if sc.kind == "beat" else sc.kind
        by_block = {"map": "zoom", "kinetic": "slide", "number": "iris", "compare": "iris", "donut": "iris", "headlines": "push",
                    "highlight": "push", "end": "slide", "verdict": "zoom", "cover": "slide", "photo": "zoom", "portrait": "push",
                    "chapter": "wipe"}
        return by_block.get(blk) or ("push", "wipe", "split", "slide")[k % 4]

    def _background(self, P: Painter, t: float, k: float) -> None:
        """Verlauf mit zwei weichen Lichtflecken, die langsam wandern und beim Szenenwechsel sanft die Lage ändern.
        Wird in Viertelauflösung gezeichnet und hochskaliert (glatte Flächen, spart ~80 % Rechenzeit)."""
        skia = P.skia
        W, H = self.W, self.H
        if not hasattr(self, "_bg"):
            self._bg = skia.Surface(W // 4, H // 4)
        c = self._bg.getCanvas()
        c.save()
        c.scale(0.25, 0.25)
        c.drawPaint(skia.Paint(Dither=True, Shader=skia.GradientShader.MakeLinear(
            [skia.Point(0, 0), skia.Point(0, H)], [P.color(cards.BG), P.color((40, 44, 56))])))
        rad = max(W, H) * 0.45
        for n, (rgb, a) in enumerate([(self.accent, 0.20), ((90, 120, 200), 0.16)]):
            phase = k * 1.3 + n * 2.1
            cx = W * (0.5 + 0.38 * math.sin(t * 0.21 + phase))
            cy = H * (0.35 + 0.28 * math.cos(t * 0.17 + phase * 0.8) + 0.3 * n)
            sh = skia.GradientShader.MakeRadial(skia.Point(cx, cy), rad, [P.color(rgb, a), P.color(rgb, 0)])
            c.drawPaint(skia.Paint(Dither=True, Shader=sh))
        vig = skia.GradientShader.MakeRadial(skia.Point(W / 2, H * 0.45), math.hypot(W, H) * 0.62, [P.color((0, 0, 0), 0), P.color((0, 0, 0), 0.42)],
                                             [0.55, 1.0])
        c.drawPaint(skia.Paint(Dither=True, Shader=vig))
        c.restore()
        P.c.drawImageRect(self._bg.makeImageSnapshot(), skia.Rect.MakeWH(W, H), skia.SamplingOptions(skia.FilterMode.kLinear))
        self._particles(P, t)

    def _particles(self, P: Painter, t: float) -> None:
        """Schwebstaub: wenige weiche Punkte in zwei Tiefen, die langsam nach oben treiben (gibt dem Bild Tiefe)."""
        if not hasattr(self, "_pts"):
            rnd = np.random.default_rng(7)
            self._pts = rnd.random((34, 5))
        W, H = self.W, self.H
        skia = P.skia
        paint = skia.Paint(AntiAlias=True)
        for x, y, z, ph, sp in self._pts:
            depth = 0.4 + 0.6 * z
            px = (x * W + math.sin(t * 0.3 + ph * 6) * self.g.u(30) * depth) % W
            py = (y * H - t * self.g.u(14 + 26 * sp) * depth) % H
            a = (0.05 + 0.12 * z) * (0.6 + 0.4 * math.sin(t * 1.3 + ph * 9))
            paint.setColor(P.color(cards.FG if ph < 0.7 else self.accent, a))
            P.c.drawCircle(px, py, self.g.u(2 + 4 * z), paint)

    def _progress(self, P: Painter, t: float) -> None:
        P.rrect(0, 0, self.W * clamp(t / self.speech_end), self.g.u(8), 0, self.accent, 0.9)
        # Kapitelmarken (lange Videos): kleine Lücken im Balken
        for sc in self.scenes:
            if sc.kind == "chapter" and sc.start > 0:
                x = self.W * clamp(sc.start / self.speech_end)
                P.rrect(x - self.g.u(3), 0, self.g.u(6), self.g.u(8), 0, cards.BG, 0.9)

    def chapter_times(self) -> list[tuple[float, str]]:
        """(Startzeit, Titel) je Kapiteltafel – für YouTube-Kapitelmarken mit echten Zeiten."""
        return [(sc.start, sc.data.get("title", "")) for sc in self.scenes if sc.kind == "chapter"]

    def _chapter(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        """Kapiteltafel: „KAPITEL 2 / 6“ als Etikett, große Kapitelnummer als Kontur im Hintergrund, Titel steigt aus
        Masken, darunter die Frage des Kapitels; eine Akzentlinie zieht sich durch das Bild."""
        from app.creator import blocks

        g = self.g
        d = sc.data
        key = ("chapter", d.get("n"))
        if key not in self._layout_cache:
            room = g.cb - g.ct
            f, lines, lh = fit(self.fonts, "display", d.get("title", ""), g.cw, room * 0.4, (120, 108, 96, 86, 76, 68, 60))
            qf, ql, qlh = fit(self.fonts, "semi", d.get("question", ""), g.cw, room * 0.25, (46, 42, 38, 34)) if d.get("question") else (None, [], 0)
            chip_h = g.u(90)
            block = chip_h + len(lines) * lh + (g.u(50) + len(ql) * qlh if ql else 0)
            y0 = g.ct + (room - block) / 2 + chip_h
            title = place(f, lines, g.x0, y0 + f.getSize() * 0.95, lh)
            q = place(qf, ql, g.x0, y0 + len(lines) * lh + g.u(50) + qf.getSize(), qlh) if ql else []
            self._layout_cache[key] = (f, title, qf, q, y0, chip_h)
        f, title, qf, q, y0, chip_h = self._layout_cache[key]
        blocks._grid(self, P, ease_out(prog(local, 0, 0.6)))
        big = self.fonts.get("display", 520 if g.h > g.w else 440)
        num = str(d.get("n", ""))
        e = ease_out(prog(local, 0.0, 0.9))
        stroke = P.skia.Paint(AntiAlias=True, Color=P.color(self.accent, 0.22 * e), Style=P.skia.Paint.kStroke_Style, StrokeWidth=g.u(4))
        P.c.drawString(num, g.x1 - big.measureText(num) + g.u(30) * (1 - e), g.ct + big.getSize() * 0.85, big, stroke)
        label = f"KAPITEL {d.get('n')}" + (f" / {d.get('total')}" if d.get("total") else "")
        P.chip(label, g.x0, y0 - chip_h, self.accent, cards.BG, 34, a=prog(local, 0.1, 0.15), scale=max(0.01, ease_back(prog(local, 0.1, 0.4))))
        for pw in title:
            blocks.rise(P, pw, f, cards.FG, prog(local, 0.25 + pw.i * 0.06, 0.45))
        u = ease_in_out(prog(local, 0.2, 0.9))
        P.rrect(0, y0 - chip_h - g.u(40), g.w * u, g.u(3), 0, self.accent, 0.5)
        for pw in q:
            blocks.rise(P, pw, qf, cards.MUTED, prog(local, 0.7 + pw.i * 0.03, 0.4))

    def _header(self, P: Painter, t: float) -> None:
        g = self.g
        f = self.fonts.get("semi", 30)
        a = 0.85 * ease_out(prog(t, 0.6, 0.5))
        if self.profile.handle:
            P.text(self.profile.handle, g.x0, g.header_y, f, cards.MUTED, a)
        if self.stand:
            s = f"Stand {self.stand}"
            P.text(s, g.x1 - f.measureText(s), g.header_y, f, cards.MUTED, a)

    def _subtitles(self, P: Painter, t: float, sc: Scene) -> None:
        g = self.g
        f = self.fonts.get("bold", 54)
        lh = f.getSize() * 1.25
        cue = self._cue(self.sub_cues, sc, t)
        if cue is None:
            return
        if sc.kind == "beat" and sc.data.get("block") == "kinetic":
            # Kernsatz steht schon groß im Bild: denselben Text nicht doppelt als Untertitel
            from app.creator.storyboard import _plain

            big, sub = _plain(sc.data.get("text", "")), _plain(" ".join(w.text for w in cue.words))
            if big and (sub in big or len(set(big.split()) & set(sub.split())) >= 0.6 * len(sub.split())):
                return
        a = ease_out(prog(t, cue.start - 0.05, 0.15)) * (1 - prog(t, cue.end - 0.08, 0.08))
        lines = [[cue.words[i].text for i in ln] for ln in cue.lines]
        top = g.sub_top + (g.sub_h - g.u(30) - len(lines) * lh) / 2  # Block mittig im Untertitelband
        placed = place(f, lines, g.x0, top + g.u(15) + f.getSize(), lh, g.cw, center=True)
        P.rrect(g.x0 - g.u(24), top, g.cw + g.u(48), len(lines) * lh + g.u(30), g.u(26), (12, 13, 16), 0.55 * a)
        for pw in placed:
            w = cue.words[pw.i]
            spoken = t >= w.start
            current = w.start <= t < max(w.end, w.start + 0.12)
            P.word(pw, f, self.accent if current else cards.FG, a * (1.0 if spoken else 0.55))

    def _cue(self, cues: dict[str, list[Cue]], sc: Scene, t: float) -> Cue | None:
        best = None
        for key in sc.part_keys:
            for cue in cues.get(key, []):
                if cue.start - 0.05 <= t < cue.end:
                    return cue
                if cue.start <= t:
                    best = cue if t < cue.end + 0.25 else best
        return best

    # ---- Szenentypen
    def _cover(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        g = self.g
        d = sc.data
        key = ("cover",)
        if key not in self._layout_cache:
            chip_h = self.fonts.get("bold", 34).getSize() * 1.65 + g.u(50)
            room = g.cb - g.ct - chip_h - g.u(60)
            f, lines, lh = fit(self.fonts, "display", d.get("title", ""), g.cw, room, (110, 100, 92, 84, 76, 68, 60, 54, 48))
            block = chip_h + len(lines) * lh + g.u(40)
            y0 = g.ct + (g.cb - g.ct - block) / 2 + chip_h  # Oberkante des Titels, Block mittig
            self._layout_cache[key] = (f, place(f, lines, g.x0, y0 + f.getSize() * 0.95, lh), lh, y0, chip_h)
        f, placed, lh, y0, chip_h = self._layout_cache[key]
        k = ease_back(prog(local, 0.1, 0.4))
        P.chip(d.get("label", "KURZ ERKLÄRT"), g.x0, y0 - chip_h, self.accent, cards.BG, 34, a=prog(local, 0.1, 0.15), scale=max(0.01, k))
        for pw in placed:
            e = ease_out(prog(local, 0.3 + pw.i * 0.07, 0.5))
            P.word(pw, f, cards.FG, e, dy=g.u(50) * (1 - e))
        last = 0.3 + len(placed) * 0.07 + 0.3
        u = ease_in_out(prog(local, last, 0.6))
        P.rrect(g.x0, placed[-1].y + lh * 0.4, g.cw * 0.42 * u, g.u(10), g.u(5), self.accent, 1)

    def _fact(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        g = self.g
        d = sc.data
        key = ("fact", d.get("card"))
        if key not in self._layout_cache:
            self._layout_cache[key] = self._fact_layout(d)
        L = self._layout_cache[key]
        label, rgb = cards.STATUS.get(d.get("status", ""), ("", cards.MUTED))
        if label:
            P.chip(label, g.x0, L["badge_y"], rgb, (255, 255, 255), 32, a=prog(local, 0.05, 0.12), scale=max(0.01, ease_back(prog(local, 0.05, 0.4))))
        t_text = 0.45
        if L["big"]:
            f, y = L["big_font"], L["big_y"]
            e = ease_out(prog(local, 0.25, 0.5))
            cnt = count_parts(d.get("big", ""))
            if cnt:
                pre, val, dec, th, post = cnt
                v = val * ease_out(prog(local, 0.3, 1.2))
                s = pre + fmt_num(v, dec, th) + post
            else:
                s = d.get("big", "")
            lines = [tokens(s)] if L["big_lines"] == 1 else wrap(f, s, g.cw)
            for n, ln in enumerate(lines):
                P.text(" ".join(ln), g.x0, y + n * f.getSize() * 1.1 + g.u(40) * (1 - e), f, self.accent, e)
            t_text = 0.8
        if L["bars"]:
            self._bars(P, L, local)
            t_text = max(t_text, 0.6 + 0.15 * len(L["bars"]))
        tf = L["text_font"]
        if self.story:  # Storyboard: Wörter steigen aus Masken, Zahlen werden angestrichen
            from app.creator import blocks

            t_mark = t_text + len(L["text"]) * 0.03 + 0.3
            for pw in L["text"]:
                if any(ch.isdigit() for ch in pw.word):
                    blocks.marker(P, pw.x, pw.y, pw.w, tf, prog(local, t_mark, 0.4), self.accent, 0.35)
            for pw in L["text"]:
                blocks.rise(P, pw, tf, cards.FG, prog(local, t_text + pw.i * 0.03, 0.4))
        else:
            for pw in L["text"]:
                e = ease_out(prog(local, t_text + pw.i * 0.035, 0.4))
                P.word(pw, tf, cards.FG, e, dy=g.u(24) * (1 - e))
        t_by = t_text + len(L["text"]) * 0.035 + 0.2
        for line, y in L["by"]:
            P.text(line, g.x0, y, L["by_font"], cards.MUTED, ease_out(prog(local, t_by, 0.4)))
        for n, (line, y) in enumerate(L["src"]):
            P.text(line, g.x0, y, L["src_font"], cards.MUTED, 0.9 * ease_out(prog(local, t_by + 0.3 + 0.1 * n, 0.4)))

    def _fact_layout(self, d: dict) -> dict:
        """Badge, Kernzahl, Balken, Aussage, Urheber, Quelle – so groß wie möglich, aber nie in die Untertitel."""
        g = self.g
        u = g.u
        bars = d.get("bars") or []
        sf = self.fonts.get("regular", 30)
        src_lines = name_list(sf, d.get("sources") or [], g.cw, 2, prefix="Quelle: ", sep="; ") if d.get("sources") else []
        by = f"– {d['by']}" if d.get("by") and d.get("status") in ("umstritten", "meinung") else ""
        byf = self.fonts.get("semi", 36)
        by_lines = wrap(byf, by, g.cw)[:2] if by else []
        lf = self.fonts.get("semi", 34)
        above = bool(bars) and max(lf.measureText(str(b.get("label", ""))) for b in bars) + u(24) > g.cw * 0.34
        badge_h = u(90)
        src_h = len(src_lines) * u(40) + (u(30) if src_lines else 0)
        by_h = u(24) + u(48) * len(by_lines) if by else 0
        room = g.cb - g.ct
        # Größen schrittweise verkleinern, bis alles passt (Kernzahl, Balkenhöhe, Text)
        for big_sizes, bar_row, text_min in (((190, 170, 150, 130, 112, 96, 84, 74), 1.0, 40), ((130, 112, 96, 84, 74, 66), 0.85, 34),
                                             ((96, 84, 74, 66, 58), 0.75, 30)):
            big_font, big_lines, big_h = None, 0, 0.0
            if d.get("big"):
                big_font = next((self.fonts.get("display", z) for z in big_sizes if self.fonts.get("display", z).measureText(nb(d["big"])) <= g.cw), None)
                big_lines = 1 if big_font else len(wrap(self.fonts.get("display", big_sizes[-1]), d["big"], g.cw))
                big_font = big_font or self.fonts.get("display", big_sizes[-1])
                big_h = big_font.getSize() * (1.15 + 1.1 * (big_lines - 1)) + u(30)
            bar_h = u((128 if above else 96) * bar_row)
            bars_h = len(bars) * bar_h + (u(20) if bars else 0)
            rest = room - badge_h - big_h - bars_h - by_h - src_h
            sizes = tuple(z for z in (66, 60, 56, 52, 48, 44, 40, 36, 34, 32, 30) if z >= text_min)
            tf, tl, tlh = fit(self.fonts, "semi", d.get("text", ""), g.cw, max(rest, u(120)), sizes)
            if len(tl) * tlh <= rest:
                break
        total = badge_h + big_h + bars_h + len(tl) * tlh + by_h + src_h
        y = g.ct + max(0.0, (room - total) / 2)
        L: dict = {"big": bool(d.get("big")), "bars": bars, "bars_above": above, "bar_h": bar_h, "bar_row": bar_row,
                   "big_font": big_font, "big_lines": big_lines, "badge_y": y}
        y += badge_h
        if L["big"]:
            L["big_y"] = y + big_font.getSize() * 0.9
            y += big_h
        if bars:
            L["bars_y"] = y
            y += bars_h
        L["text_font"] = tf
        L["text"] = place(tf, tl, g.x0, y + tf.getSize(), tlh)
        y += len(tl) * tlh
        L["by_font"] = byf
        L["by"] = [(" ".join(ln), y + u(50) + u(48) * n) for n, ln in enumerate(by_lines)]
        y += by_h
        L["src_font"] = sf
        L["src"] = [(ln, y + u(30) + u(40) * (n + 1)) for n, ln in enumerate(src_lines)]
        return L

    def _bars(self, P: Painter, L: dict, local: float) -> None:
        """Balken wachsen gestaffelt; lange Bezeichnungen stehen über dem Balken."""
        g = self.g
        u = g.u
        from app.creator import parties

        bars, is_party = parties.ordered(L["bars"])
        vals = [abs(float(b.get("value") or 0)) for b in bars]
        mx = max(vals) or 1
        lf = self.fonts.get("semi", 34)
        vf = self.fonts.get("bold", 34)
        above = L["bars_above"]
        label_w = 0 if above else max(lf.measureText(str(b.get("label", ""))) for b in bars) + u(24)
        track = g.cw - label_w
        bh = u(54) * L["bar_row"]
        for n, b in enumerate(bars):
            y = L["bars_y"] + n * L["bar_h"]
            e = ease_out(prog(local, 0.35 + n * 0.15, 0.8))
            a = ease_out(prog(local, 0.3 + n * 0.15, 0.3))
            lab = str(b.get("label", ""))
            while lab and lf.measureText(lab) > g.cw:
                lab = lab[:-2] + "…"
            if above:
                P.text(lab, g.x0, y + u(32), lf, cards.FG, a)
                y += u(48)
            else:
                P.text(lab, g.x0, y + u(12) + bh / 2 + lf.getSize() * 0.36, lf, cards.FG, a)
            P.rrect(g.x0 + label_w, y + u(12), track, bh, u(12), cards.LINE, 0.5 * a)
            bw = max(u(14), track * vals[n] / mx) * e
            fill = parties.color(str(b.get("label", ""))) if is_party else self.accent
            P.rrect(g.x0 + label_w, y + u(12), bw, bh, u(12), fill, a)
            if is_party and parties.is_dark(fill):
                P.rrect(g.x0 + label_w, y + u(12), bw, bh, u(12), (205, 205, 212), 0.7 * a, stroke=u(3))
            v = float(b.get("value") or 0)
            shown = nb(str(b.get("shown") or fmt_num(v, 0 if v.is_integer() else 1, True)))
            sw = vf.measureText(shown)
            inside = bw - sw - u(24) > 0
            x = g.x0 + label_w + (bw - sw - u(16) if inside else bw + u(14))
            ink = cards.FG if is_party and parties.is_dark(fill) else cards.BG
            P.text(shown, x, y + u(12) + bh / 2 + vf.getSize() * 0.36, vf, ink if inside else cards.FG, prog(local, 0.75 + n * 0.15, 0.3))

    def _caption(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        """Arbeitstitel als Kontext oben, darunter große Untertitel Wort für Wort, unten die Quellen des Abschnitts."""
        g = self.g
        tf = self.fonts.get("semi", 34)
        key = ("caption_title",)
        if key not in self._layout_cache:
            self._layout_cache[key] = [" ".join(ln) for ln in fit(self.fonts, "semi", self.r.get("title", ""), g.cw - g.u(28), g.u(90), (34, 30))[1]]
        title_lines = self._layout_cache[key]
        tlh = tf.getSize() * 1.3
        ty = g.ct + g.u(10)
        a0 = 0.8 * ease_out(prog(local, 0.0, 0.4))
        P.rrect(g.x0, ty - g.u(4), g.u(8), tlh * len(title_lines) - g.u(4), g.u(4), self.accent, a0)
        for n, ln in enumerate(title_lines):
            P.text(ln, g.x0 + g.u(28), ty + tf.getSize() * 0.95 + n * tlh, tf, cards.MUTED, a0)
        self._part_sources(P, sc, t)
        cue = self._cue(self.big_cues, sc, t)
        if cue is None:
            return
        f = self.fonts.get("display", 84)
        lh = f.getSize() * 1.18
        lines = [[cue.words[i].text for i in ln] for ln in cue.lines]
        mid = (ty + tlh * len(title_lines) + g.cb - g.u(60)) / 2
        top = mid - len(lines) * lh / 2 + f.getSize() * 0.85
        placed = place(f, lines, g.x0, top, lh)
        out = 1 - ease_in_out(prog(t, cue.end - 0.12, 0.12))
        for pw in placed:
            w = cue.words[pw.i]
            e = ease_out(prog(t, w.start - 0.06, 0.18))
            current = w.start <= t < max(w.end, w.start + 0.15)
            P.word(pw, f, self.accent if current else cards.FG, e * out, dy=g.u(18) * (1 - e), scale=0.9 + 0.1 * e)

    def _part_sources(self, P: Painter, sc: Scene, t: float) -> None:
        """Quellen des gerade gesprochenen Segments unten einblenden (Namen aus der DB, wie in der Beschreibung)."""
        cur = None
        for p in self.parts:
            if p.key in sc.part_keys and p.start - 0.3 <= t:
                cur = p
        if cur is None or not cur.key.startswith("seg"):
            return
        seg = (self.r.get("segments") or [])[int(cur.key[3:])]
        srcs = self.r.get("sources") or {}
        names = list(dict.fromkeys(srcs[x]["name"] for x in seg.get("refs") or [] if x in srcs))
        if not names:
            return
        f = self.fonts.get("regular", 30)
        line = name_list(f, names, self.g.cw, 1, prefix="Quelle: ")[0]
        a = 0.9 * ease_out(prog(t, cur.start, 0.5)) * (1 - prog(t, cur.end + 0.1, 0.2))
        P.text(line, self.g.x0, self.g.cb, f, cards.MUTED, a)

    def _verdict_layout(self, d: dict) -> dict:
        g = self.g
        rating = (d.get("rating") or "").strip()
        stamp = next((self.fonts.get("display", z) for z in (64, 58, 52, 46, 40)
                      if self.fonts.get("display", z).measureText(rating.upper()) + g.u(64) <= g.cw - g.u(20)), self.fonts.get("display", 40))
        label_f = self.fonts.get("bold", 32)
        room = g.cb - g.ct
        claim_txt = f"„{claim_text(d.get('claim', ''))}“"
        summary = complete_sentences(d.get("summary", ""))
        stamp_h = stamp.getSize() * 1.85 + g.u(70)
        cf, cl, clh = fit(self.fonts, "semi", claim_txt, g.cw, room * 0.42, (64, 58, 52, 46, 42, 38, 34))
        rest = room - g.u(60) - len(cl) * clh - stamp_h
        sf, sl, slh = fit(self.fonts, "regular", summary, g.cw, max(rest, g.u(80)), (44, 40, 38, 36, 34)) if summary else (label_f, [], 0)
        total = g.u(60) + len(cl) * clh + stamp_h + len(sl) * slh
        y = g.ct + max(0.0, (room - total) / 2)
        L = {"label_y": y + label_f.getSize(), "label_f": label_f, "cf": cf}
        L["claim"] = place(cf, cl, g.x0, y + g.u(60) + cf.getSize(), clh)
        y += g.u(60) + len(cl) * clh
        L["stamp_font"], L["y_st"] = stamp, y + stamp_h / 2
        y += stamp_h
        L["sf"], L["summ"] = sf, place(sf, sl, g.x0, y + sf.getSize(), slh)
        return L

    def _verdict(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        g = self.g
        d = sc.data
        key = ("verdict",)
        if key not in self._layout_cache:
            self._layout_cache[key] = self._verdict_layout(d)
        L = self._layout_cache[key]
        P.text("DIE BEHAUPTUNG", g.x0, L["label_y"], L["label_f"], cards.MUTED, ease_out(prog(local, 0.05, 0.3)))
        for pw in L["claim"]:
            e = ease_out(prog(local, 0.2 + pw.i * 0.04, 0.4))
            P.word(pw, L["cf"], cards.FG, e, dy=g.u(20) * (1 - e))
        rating = (d.get("rating") or "").strip()
        rgb = cards.RATINGS.get(rating.lower(), (150, 150, 160))
        t_st = 0.4 + min(len(L["claim"]), 40) * 0.04 + 0.3
        e = prog(local, t_st, 0.45)
        if e > 0 and rating:
            # Stempel: fällt mit leichter Drehung auf die Fläche
            f = L["stamp_font"]
            label = rating.upper()
            w, h = f.measureText(label) + g.u(64), f.getSize() * 1.85
            s = 1.35 - 0.35 * ease_out(e)
            a = clamp(e * 3)
            P.c.save()
            P.c.translate(g.x0 + g.u(10) + w / 2, L["y_st"])
            P.c.rotate(-3 - 5 * (1 - ease_out(e)))
            P.c.scale(s, s)
            P.rrect(-w / 2, -h / 2, w, h, g.u(18), rgb, 0.18 * a)
            P.rrect(-w / 2, -h / 2, w, h, g.u(18), rgb, a, stroke=g.u(6))
            P.text(label, -w / 2 + g.u(32), f.getSize() * 0.36, f, rgb, a)
            P.c.restore()
        for pw in L["summ"]:
            k = ease_out(prog(local, t_st + 0.5 + min(pw.i, 60) * 0.02, 0.4))
            P.word(pw, L["sf"], cards.FG, 0.92 * k, dy=g.u(16) * (1 - k))

    def _end_layout(self, sc: Scene) -> dict:
        g = self.g
        u = g.u
        bottom = g.cb if sc.subtitles and sc.part_keys else g.h - g.b - u(40)
        pts = [p for p in (self.r.get("open_points") or []) if p.strip()][:3]  # nicht der interne Prüfhinweis (caveat)
        srcs = self.r.get("sources") or {}
        names = list(dict.fromkeys(srcs[x]["name"] for x in G.used_sources(self.r, srcs)))
        nf = self.fonts.get("regular", 32)
        hf = self.fonts.get("bold", 52)
        qf = self.fonts.get("bold", 44)
        for size in (44, 40, 36, 32):
            pf = self.fonts.get("semi", size)
            plh = pf.getSize() * 1.27
            wrapped = [wrap(pf, p, g.cw - u(50))[:4] for p in pts]
            name_lines = name_list(nf, names, g.cw, 3)
            head_h = u(110) if pts else 0
            pts_h = sum(len(w) * plh + u(34) for w in wrapped)
            src_h = u(40) + u(80) + len(name_lines) * u(46)
            total = head_h + pts_h + src_h
            if total <= bottom - g.ct:
                break
        y = g.ct + max(0.0, (bottom - g.ct - total) / 2)
        L: dict = {"head_y": y + hf.getSize() if pts else None, "hf": hf, "pf": pf, "nf": nf, "qf": qf, "points": []}
        y += head_h
        for w in wrapped:
            L["points"].append((place(pf, w, g.x0 + u(50), y + pf.getSize(), plh), y + pf.getSize() * 0.62))
            y += len(w) * plh + u(34)
        L["line_y"] = y + u(10)
        L["q_y"] = y + u(40) + qf.getSize() * 1.2
        L["names"] = [(ln, L["q_y"] + u(60) + n * u(46)) for n, ln in enumerate(name_lines)]
        return L

    def _end(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        g = self.g
        key = ("end",)
        if key not in self._layout_cache:
            self._layout_cache[key] = self._end_layout(sc)
        L = self._layout_cache[key]
        if L["head_y"] is not None:
            P.text("Was noch offen ist", g.x0, L["head_y"], L["hf"], cards.FG, ease_out(prog(local, 0.05, 0.4)))
        for n, (placed, dot_y) in enumerate(L["points"]):
            e = ease_out(prog(local, 0.4 + n * 0.5, 0.45))
            P.c.save()
            P.c.translate(-g.u(30) * (1 - e), 0)
            r = g.u(9)
            P.rrect(g.x0, dot_y - r, 2 * r, 2 * r, r, self.accent, e)
            for pw in placed:
                P.word(pw, L["pf"], cards.FG, e)
            P.c.restore()
        e1 = ease_out(prog(local, 0.4 + len(L["points"]) * 0.5, 0.5))
        P.rrect(g.x0, L["line_y"], g.cw * e1, g.u(3), g.u(1.5), cards.LINE, 1)
        P.text("Quellen in der Beschreibung", g.x0, L["q_y"], L["qf"], self.accent, e1)
        for n, (ln, y) in enumerate(L["names"]):
            P.text(ln, g.x0, y, L["nf"], cards.MUTED, ease_out(prog(local, 0.6 + len(L["points"]) * 0.5 + n * 0.15, 0.4)))


# ---------------------------------------------------------------- Rendern
def story_beats(result: dict, story: bool) -> list[dict] | None:
    return ((result.get("storyboard") or {}).get("beats") or None) if story else None


def render(result: dict, profile: cards.Profile, out_path: Path, voice: str | None, speed: float = 1.0, on_progress=None,
           fmt: str = "9x16", story: bool = False) -> dict:
    """Video erzeugen → {seconds, frames, voice}. on_progress(0..1) wird regelmäßig aufgerufen."""
    import skia

    def tick(x: float) -> None:
        if on_progress:
            on_progress(clamp(x))

    parts, pcm, total = synthesize(result, voice, speed, on_progress=lambda x: tick(0.25 * x))
    vid = Video(result, profile, parts, total, fmt, story_beats(result, story))
    W, H = vid.W, vid.H
    frames = int(math.ceil(vid.duration * FPS))
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK_DIR) as d:
        wav = Path(d) / "voice.wav"
        if pcm is not None:
            write_wav(wav, pcm, vid.duration)
        tmp = Path(d) / "out.mp4"
        cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0"]
        if pcm is not None:
            cmd += ["-i", str(wav)]
        else:  # stille Tonspur, damit Plattformen und Schnittprogramme das Video normal behandeln
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono"]
        cmd += ["-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-profile:v", "high", "-threads", "3", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                "-t", f"{frames / FPS:.3f}", "-movflags", "+faststart", str(tmp)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        buf = np.zeros((H, W, 4), dtype=np.uint8)
        surface = skia.Surface(buf, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)  # natives Format (RGBA wäre ~5× langsamer)
        canvas = surface.getCanvas()
        try:
            for n in range(frames):
                canvas.clear(skia.ColorBLACK)
                vid.frame(canvas, n / FPS)
                surface.flushAndSubmit()
                proc.stdin.write(memoryview(buf))
                if n % 15 == 0:
                    tick(0.25 + 0.73 * n / frames)
            proc.stdin.close()
            if proc.wait(timeout=300) != 0:
                raise RuntimeError("ffmpeg fehlgeschlagen")
        except BaseException:
            proc.kill()
            raise
        shutil.move(tmp, out_path)
    tick(1.0)
    return {"seconds": round(vid.duration, 1), "frames": frames, "voice": voice or None}


def preview_video(result: dict, profile: cards.Profile, fmt: str = "9x16", story: bool = False) -> Video:
    parts, _, total = synthesize(result, None)
    return Video(result, profile, parts, total, fmt, story_beats(result, story))


def scene_png(vid: Video, n: int, width: int = 540) -> bytes:
    """Fertig aufgebaute Szene n (kurz vor ihrem Ende, ohne Stimme) als PNG – Vorschau im Skript-Editor."""
    import skia

    sc = vid.scenes[n]
    surface = skia.Surface(vid.W, vid.H)
    vid.frame(surface.getCanvas(), max(sc.start, sc.end - 0.45))
    img = surface.makeImageSnapshot()
    if width and width < vid.W:
        img = img.resize(width, round(vid.H * width / vid.W))
    return bytes(img.encodeToData())


def poster(result: dict, profile: cards.Profile, t: float | None = None, fmt: str = "9x16") -> bytes:
    """Einzelbild (PNG) zu Zeitpunkt t ohne Stimme – für Tests und Vorschau."""
    import skia

    vid = preview_video(result, profile, fmt)
    surface = skia.Surface(vid.W, vid.H)
    vid.frame(surface.getCanvas(), vid.duration / 2 if t is None else t)
    return bytes(surface.makeImageSnapshot().encodeToData())


def scene_list(vid: Video) -> list[dict]:
    """Szenen mit ihren Abschnitten für den Skript-Editor (Reihenfolge wie im Video)."""
    names = {"cover": "Titel", "fact": "Faktenkarte", "caption": "Großer Text", "verdict": "Urteil", "end": "Abschluss", "chapter": "Kapitel"}
    from app.creator.storyboard import BLOCK_LABELS

    out = []
    for n, sc in enumerate(vid.scenes):
        beat = sc.data.get("_i") if sc.kind == "beat" else None
        out.append({"n": n, "kind": sc.kind, "label": BLOCK_LABELS.get(sc.data.get("block"), "Baustein") if sc.kind == "beat" else names.get(sc.kind, sc.kind),
                    "parts": sc.part_keys, "card": sc.data.get("card") if sc.kind == "fact" else None, "beat": beat,
                    "start": round(sc.start, 1), "end": round(sc.end, 1)})
    return out


# ---------------------------------------------------------------- Job
def video_path(output_id: int, fmt: str = "9x16") -> Path:
    p = VIDEO_DIR / f"{output_id}-{fmt}.mp4"
    legacy = VIDEO_DIR / f"{output_id}.mp4"  # vor den Formaten: nur 9:16
    if fmt == "9x16" and not p.exists() and legacy.exists():
        legacy.rename(p)
    return p


def settings_of(cfg) -> tuple[cards.Profile, str, float]:
    return (cards.Profile(handle=cfg.creator_handle or "", accent=cards.hex_rgb(cfg.creator_accent)),
            cfg.creator_voice or "thorsten", float(cfg.creator_speech_rate or 1.0))


def all_states(x) -> dict:
    """creator_outputs.video → {Format: Status}; ältere Einträge (ein Video, 9:16) werden übernommen."""
    v = dict(x.video or {})
    return {"9x16": v} if "status" in v else v


def state(x, cfg, fmt: str) -> dict:
    """Videostatus eines Formats; `stale` = Inhalt, Profil oder Stimme seitdem geändert."""
    v = dict(all_states(x).get(fmt) or {})
    if not v:
        return {"status": "none", "format": fmt}
    v["format"] = fmt
    if v.get("status") == "done":
        profile, voice, speed = settings_of(cfg)
        v["stale"] = v.get("hash") != content_hash(x.result or {}, profile, voice if v.get("voice") else None, speed, fmt, bool(v.get("story")))
        if not video_path(x.id, fmt).exists():
            return {"status": "none", "format": fmt}
    return v


async def _set_state(output_id: int, fmt: str, value: dict, only_if_running: bool = False) -> None:
    from app.db.models import CreatorOutput
    from app.db.session import SessionLocal

    async with SessionLocal() as s:
        x = await s.get(CreatorOutput, output_id)
        if x is None:
            return
        states = all_states(x)
        if only_if_running and (states.get(fmt) or {}).get("status") != "running":
            return
        states[fmt] = value
        x.video = states
        await s.commit()


async def render_output(output_id: int, with_voice: bool = True, fmt: str = "9x16", story: bool = False) -> None:
    """Job: Video zu einem Creator-Ergebnis rendern; Fortschritt alle ~2 s in creator_outputs.video[fmt]."""
    import asyncio
    from datetime import UTC, datetime

    from app.db.models import CreatorOutput, LlmSettings
    from app.db.session import SessionLocal

    fmt = fmt if fmt in FORMATS else "9x16"
    async with SessionLocal() as s:
        x = await s.get(CreatorOutput, output_id)
        cfg = await s.get(LlmSettings, 1)
        if x is None or not x.result:
            return
        result = dict(x.result)
        profile, voice, speed = settings_of(cfg)
        voice_used = voice if with_voice else None
        story = story and bool(story_beats(result, True))
        base = {"requested": (all_states(x).get(fmt) or {}).get("requested"), "voice": voice_used, "speed": speed, "story": story,
                "hash": content_hash(result, profile, voice_used, speed, fmt, story)}
    await _set_state(output_id, fmt, {**base, "status": "running", "progress": 0.0})

    progress = {"v": 0.0}
    done = asyncio.Event()

    async def report() -> None:
        last = -1.0
        while not done.is_set():
            try:
                await asyncio.wait_for(done.wait(), timeout=2.0)
            except TimeoutError:
                pass
            if progress["v"] != last and not done.is_set():
                last = progress["v"]
                await _set_state(output_id, fmt, {**base, "status": "running", "progress": round(last, 3)}, only_if_running=True)

    reporter = asyncio.create_task(report())
    path = video_path(output_id, fmt)
    try:
        info = await asyncio.to_thread(render, result, profile, path, voice_used, speed, lambda p: progress.__setitem__("v", p), fmt, story)
        final = {**base, "status": "done", "progress": 1.0, **info, "size": path.stat().st_size,
                 "finished": datetime.now(UTC).isoformat(timespec="seconds")}
    except Exception as e:  # noqa: BLE001 – Status für die App, Details im Log
        log.exception("video %s/%s failed", output_id, fmt)
        final = {**base, "status": "error", "error": f"{type(e).__name__}: {str(e)[:200]}"}
    finally:
        done.set()
        await reporter
    await _set_state(output_id, fmt, final)
