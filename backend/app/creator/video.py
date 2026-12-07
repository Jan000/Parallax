"""Animiertes Erklärvideo (9:16, 1080×1920, 30 fps) aus einem Creator-Ergebnis – lokal mit Skia + ffmpeg.

Ablauf (Job `render_creator_video`, Queue `media`):
1. Sprechstimme mit Wortzeiten (`voice.synthesize`, Piper) oder ohne Stimme mit geschätzten Zeiten.
2. Szenen aus dem Ablaufplan: Einstieg → Titelszene, Segment mit Faktenkarte → Kartenszene (Status, Kernwert zählt
   hoch, Balken wachsen, Aussage, Quelle), Segment ohne Karte → große Wort-für-Wort-Untertitel (bei einer
   Behauptungsprüfung beim ersten Mal die Urteilsszene), Schluss → offene Punkte und Quellen.
3. Bild für Bild rendern (Skia, Vektorgrafik mit Kantenglättung) und direkt an ffmpeg (H.264 + AAC) weiterreichen.

Text steht nur in den Schutzzonen der Plattformen (cards.FORMATS["9x16"]). Inhalte kommen ausschließlich aus dem
Ergebnis (Texte, Karten, Quellen aus der DB); das Video fügt nichts hinzu.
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

W, H, FPS = 1080, 1920, 30
SAFE_L, SAFE_T, SAFE_R, SAFE_B = cards.FORMATS["9x16"][2]
X0, X1 = SAFE_L, W - SAFE_R
CW = X1 - X0
VIDEO_DIR = Path("/data/media/creator")
WORK_DIR = Path("/data/media/work")
END_HOLD = 2.2  # Abschlussszene steht nach dem letzten Wort noch so lange
END_HOLD_VERDICT = 2.5  # zusätzlich, wenn das Urteil den Schluss belegt und die Abschlussszene erst danach kommt
SUB_TOP = 1265  # Untertitelband (unter dem Karteninhalt, über der unteren Schutzzone)
CONTENT_BOTTOM = 1215
RENDER_VERSION = 1  # bei Änderungen am Aussehen erhöhen → vorhandene Videos gelten als veraltet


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


def mix(a: tuple, b: tuple, k: float) -> tuple:
    return tuple(int(round(x + (y - x) * k)) for x, y in zip(a, b, strict=True))


def content_hash(result: dict, profile: cards.Profile, voice: str | None, speed: float) -> str:
    """Fingerabdruck aller Inhalte, die im Video erscheinen (veraltet, sobald sich einer ändert)."""
    keys = ("title", "hook", "segments", "outro", "cards", "open_points", "caveat", "verdict", "stand", "sources")
    data = {k: result.get(k) for k in keys}
    data["_p"] = [profile.handle, list(profile.accent), voice or "", round(speed, 2), RENDER_VERSION]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


class Fonts:
    def __init__(self) -> None:
        import skia

        self.skia = skia
        self.faces = {k: skia.Typeface.MakeFromFile(p) for k, p in
                      {"regular": cards.FONT, "bold": cards.BOLD, "semi": cards.SEMI, "display": cards.DISPLAY}.items()}
        self._cache: dict = {}

    def get(self, face: str, size: float):
        key = (face, round(size, 1))
        f = self._cache.get(key)
        if f is None:
            f = self.skia.Font(self.faces[face], size)
            f.setSubpixel(True)
            f.setEdging(self.skia.Font.Edging.kAntiAlias)
            self._cache[key] = f
        return f


def wrap(font, text: str, width: float) -> list[list[str]]:
    lines: list[list[str]] = []
    cur: list[str] = []
    for w in text.split():
        if cur and font.measureText(" ".join(cur + [w])) > width:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def fit(fonts: Fonts, face: str, text: str, width: float, max_h: float, sizes, lh: float = 1.18):
    """Größte Schrift, mit der der Text in die Fläche passt → (Font, Zeilen, Zeilenhöhe)."""
    for size in sizes:
        f = fonts.get(face, size)
        lines = wrap(f, text, width)
        if len(lines) * size * lh <= max_h and all(f.measureText(" ".join(ln)) <= width for ln in lines):
            return f, lines, size * lh
    f = fonts.get(face, sizes[-1])
    lines = wrap(f, text, width)
    keep = max(1, int(max_h // (sizes[-1] * lh)))
    if len(lines) > keep:
        lines = lines[:keep]
        lines[-1] = lines[-1] + ["…"]
    return f, lines, sizes[-1] * lh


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


def claim_text(claim: str) -> str:
    """Behauptung ohne Herkunftsangabe/Links und ohne äußere Anführungszeichen."""
    c = re.sub(r"\(Herkunft[^)]*\)", "", claim or "")
    c = re.sub(r"https?://\S+", "", c)
    c = re.sub(r"\s+", " ", c).strip()
    return c.strip("„“\"”'‚‘ ").strip()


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


def build_cues(fonts: Fonts, parts: list[Part], face: str, size: float, width: float, max_lines: int) -> dict[str, list[Cue]]:
    """Wörter je Abschnitt zu Untertitel-Blöcken (höchstens max_lines Zeilen), Satzende beendet einen Block."""
    f = fonts.get(face, size)
    res: dict[str, list[Cue]] = {}
    for p in parts:
        cues, cur = [], []
        for w in p.words:
            cand = cur + [w]
            if cur and len(wrap(f, " ".join(x.text for x in cand), width)) > max_lines:
                cues.append(cur)
                cur = [w]
                continue
            cur = cand
            if len(cur) >= 4 and sentence_end(w.text, " ".join(x.text for x in cur[-3:-1])):
                cues.append(cur)
                cur = []
        if cur:
            cues.append(cur)
        out = []
        for k, ws in enumerate(cues):
            end = cues[k + 1][0].start if k + 1 < len(cues) else p.end + 0.3
            cue = Cue(ws, ws[0].start, max(end, ws[-1].end))
            idx, lines = 0, []
            for ln in wrap(f, " ".join(x.text for x in ws), width):
                lines.append(list(range(idx, idx + len(ln))))
                idx += len(ln)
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
        """Etikett mit Hintergrund; y = Oberkante. → Höhe."""
        f = self.fonts.get("bold", size)
        tw = f.measureText(label)
        pad_x, h = size * 0.6, size * 1.65
        self.c.save()
        self.c.translate(x, y + h / 2)
        self.c.scale(scale, scale)
        self.rrect(0, -h / 2, tw + 2 * pad_x, h, h / 2, bg, a)
        self.text(label, pad_x, size * 0.36, f, fg, a)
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
    def __init__(self, result: dict, profile: cards.Profile, parts: list[Part], total: float) -> None:
        self.r = result
        self.profile = profile
        self.accent = profile.accent
        self.parts = parts
        self.speech_end = total
        self.duration = total + END_HOLD + (END_HOLD_VERDICT if self._verdict_at_end() else 0.0)
        self.fonts = Fonts()
        self.stand = G._de_iso(result.get("stand"))
        self.slides = G.deck(result)
        self.scenes = self._scenes()
        self.sub_cues = build_cues(self.fonts, parts, "bold", 54, CW, 2)
        self.big_cues = build_cues(self.fonts, parts, "display", 84, CW, 4)
        self._layout_cache: dict = {}

    # ---- Aufbau
    def _verdict_at_end(self) -> bool:
        """Urteil und keine Szene ohne Karte davor → Urteil zum Schluss, Abschlussszene steht länger."""
        if not self.r.get("verdict"):
            return False
        n_cards = len(self.r.get("cards") or [])
        return all(p.card is not None and 1 <= p.card <= n_cards for p in self.parts if p.key.startswith("seg"))

    def _scenes(self) -> list[Scene]:
        facts = {sl["card"]: sl for sl in self.slides if sl["type"] == "fact"}
        verdict = next((sl for sl in self.slides if sl["type"] == "verdict"), None)
        end_slide = next((sl for sl in self.slides if sl["type"] == "end"), {"points": []})
        cover = self.slides[0]
        scenes: list[Scene] = []
        for p in self.parts:
            if p.key == "hook":
                sc = Scene("cover", p.start, p.end, [p.key], cover)
            elif p.key == "outro" and verdict is not None:
                # Urteil nicht schon bei einem Segment ohne Karte gezeigt: zum Schluss, danach die Abschlussszene
                scenes.append(Scene("verdict", p.start, p.end, [p.key], verdict))
                verdict = None
                sc = Scene("end", p.end + PART_PAUSE, p.end + PART_PAUSE, [], end_slide)
            elif p.key == "outro":
                sc = Scene("end", p.start, p.end, [p.key], end_slide)
            elif p.card is not None and (p.card - 1) in facts:
                if scenes and scenes[-1].kind == "fact" and scenes[-1].data.get("card") == p.card - 1:
                    scenes[-1].part_keys.append(p.key)
                    scenes[-1].end = p.end
                    continue
                sc = Scene("fact", p.start, p.end, [p.key], facts[p.card - 1])
            elif verdict is not None:
                sc = Scene("verdict", p.start, p.end, [p.key], verdict)
                verdict = None
            else:
                if scenes and scenes[-1].kind == "caption":
                    scenes[-1].part_keys.append(p.key)
                    scenes[-1].end = p.end
                    continue
                sc = Scene("caption", p.start, p.end, [p.key], subtitles=False)
            scenes.append(sc)
        if not scenes:
            scenes.append(Scene("end", 0, 0, [], end_slide))
        # Szenen schließen lückenlos aneinander: Wechsel in der Pause zwischen den Abschnitten
        starts = [sc.start for sc in scenes]
        for k, sc in enumerate(scenes):
            sc.start = 0.0 if k == 0 else starts[k] - PART_PAUSE / 2
            sc.end = starts[k + 1] - PART_PAUSE / 2 if k + 1 < len(scenes) else self.duration
        return scenes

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
        local = t - sc.start
        exit_k = ease_in_out(prog(t, sc.end - 0.28, 0.28)) if k + 1 < len(self.scenes) else 0.0
        canvas.save()
        if exit_k > 0:
            canvas.translate(0, -40 * exit_k)
        alpha = 1 - exit_k
        if alpha < 1:
            canvas.saveLayerAlpha(None, int(alpha * 255))
        getattr(self, f"_{sc.kind}")(P, sc, local, t)
        if alpha < 1:
            canvas.restore()
        canvas.restore()
        self._header(P, t, sc)
        if sc.subtitles:
            self._subtitles(P, t, sc)
        self._progress(P, t)

    def _background(self, P: Painter, t: float, k: float) -> None:
        """Verlauf mit zwei weichen Lichtflecken, die langsam wandern und beim Szenenwechsel sanft die Lage ändern.
        Wird in Viertelauflösung gezeichnet und hochskaliert (glatte Flächen, spart ~80 % Rechenzeit)."""
        skia = P.skia
        if not hasattr(self, "_bg"):
            self._bg = skia.Surface(W // 4, H // 4)
        c = self._bg.getCanvas()
        c.save()
        c.scale(0.25, 0.25)
        top, bottom = cards.BG, (40, 44, 56)
        c.drawPaint(skia.Paint(Dither=True, Shader=skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, H)], [P.color(top), P.color(bottom)])))
        for n, (rgb, a, r) in enumerate([(self.accent, 0.20, 820), ((90, 120, 200), 0.16, 900)]):
            phase = k * 1.3 + n * 2.1
            cx = W * (0.5 + 0.38 * math.sin(t * 0.21 + phase))
            cy = H * (0.35 + 0.28 * math.cos(t * 0.17 + phase * 0.8) + 0.3 * n)
            sh = skia.GradientShader.MakeRadial(skia.Point(cx, cy), r, [P.color(rgb, a), P.color(rgb, 0)])
            c.drawPaint(skia.Paint(Dither=True, Shader=sh))
        c.restore()
        P.c.drawImageRect(self._bg.makeImageSnapshot(), skia.Rect.MakeWH(W, H), skia.SamplingOptions(skia.FilterMode.kLinear))

    def _progress(self, P: Painter, t: float) -> None:
        P.rrect(0, 0, W * clamp(t / self.speech_end), 8, 0, self.accent, 0.9)

    def _header(self, P: Painter, t: float, sc: Scene) -> None:
        f = self.fonts.get("semi", 30)
        a = 0.85 * ease_out(prog(t, 0.6, 0.5))
        y = SAFE_T + 30
        if self.profile.handle:
            P.text(self.profile.handle, X0, y, f, cards.MUTED, a)
        if self.stand:
            s = f"Stand {self.stand}"
            P.text(s, X1 - f.measureText(s), y, f, cards.MUTED, a)

    def _subtitles(self, P: Painter, t: float, sc: Scene) -> None:
        f = self.fonts.get("bold", 54)
        lh = 54 * 1.25
        cue = self._cue(self.sub_cues, sc, t)
        if cue is None:
            return
        a = ease_out(prog(t, cue.start - 0.05, 0.15)) * (1 - prog(t, cue.end - 0.08, 0.08))
        lines = [[cue.words[i].text for i in ln] for ln in cue.lines]
        placed = place(f, lines, X0, SUB_TOP + 54, lh, CW, center=True)
        h = len(lines) * lh + 30
        P.rrect(X0 - 24, SUB_TOP - 6, CW + 48, h, 26, (12, 13, 16), 0.55 * a)
        for pw in placed:
            w = cue.words[pw.i]
            spoken = t >= w.start
            current = w.start <= t < max(w.end, w.start + 0.12)
            rgb = self.accent if current else cards.FG
            P.word(pw, f, rgb, a * (1.0 if spoken else 0.55))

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
        d = sc.data
        key = ("cover",)
        if key not in self._layout_cache:
            f, lines, lh = fit(self.fonts, "display", d.get("title", ""), CW, 600, (110, 100, 92, 84, 76, 68, 60, 54))
            y0 = 560 + (600 - len(lines) * lh) / 2  # Oberkante des Titels, mittig zwischen Kopf und Untertiteln
            self._layout_cache[key] = (f, place(f, lines, X0, y0 + f.getSize() * 0.95, lh), lh, y0)
        f, placed, lh, y0 = self._layout_cache[key]
        k = ease_back(prog(local, 0.1, 0.4))
        P.chip(d.get("label", "KURZ ERKLÄRT"), X0, y0 - 110, self.accent, cards.BG, 34, a=prog(local, 0.1, 0.15), scale=max(0.01, k))
        for pw in placed:
            e = ease_out(prog(local, 0.3 + pw.i * 0.07, 0.5))
            P.word(pw, f, cards.FG, e, dy=50 * (1 - e))
        last = 0.3 + len(placed) * 0.07 + 0.3
        u = ease_in_out(prog(local, last, 0.6))
        P.rrect(X0, placed[-1].y + lh * 0.4, CW * 0.42 * u, 10, 5, self.accent, 1)

    def _fact(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        d = sc.data
        key = ("fact", d.get("card"))
        if key not in self._layout_cache:
            self._layout_cache[key] = self._fact_layout(d)
        L = self._layout_cache[key]
        label, rgb = cards.STATUS.get(d.get("status", ""), ("", cards.MUTED))
        if label:
            P.chip(label, X0, L["badge_y"], rgb, (255, 255, 255), 32, a=prog(local, 0.05, 0.12), scale=max(0.01, ease_back(prog(local, 0.05, 0.4))))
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
            for n, ln in enumerate([s.split()] if L["big_lines"] == 1 else wrap(f, s, CW)):
                P.text(" ".join(ln), X0, y + n * f.getSize() * 1.1 + 40 * (1 - e), f, self.accent, e)
            t_text = 0.8
        if L["bars"]:
            self._bars(P, L, local)
            t_text = max(t_text, 0.6 + 0.15 * len(L["bars"]))
        tf = L["text_font"]
        for pw in L["text"]:
            e = ease_out(prog(local, t_text + pw.i * 0.035, 0.4))
            P.word(pw, tf, cards.FG, e, dy=24 * (1 - e))
        t_by = t_text + len(L["text"]) * 0.035 + 0.2
        for line, y in L["by"]:
            P.text(line, X0, y, L["by_font"], cards.MUTED, ease_out(prog(local, t_by, 0.4)))
        if L["src"]:
            sf = L["src_font"]
            for n, (line, y) in enumerate(L["src"]):
                P.text(line, X0, y, sf, cards.MUTED, 0.9 * ease_out(prog(local, t_by + 0.3 + 0.1 * n, 0.4)))

    def _fact_layout(self, d: dict) -> dict:
        L: dict = {"big": bool(d.get("big")), "bars": d.get("bars") or []}
        src = "Quelle: " + "; ".join(d.get("sources") or []) if d.get("sources") else ""
        sf = self.fonts.get("regular", 30)
        src_lines = wrap(sf, src, CW)[:2] if src else []
        blocks = 70  # Badge
        if L["big"]:
            # einzeilig so groß wie möglich (gemessen am Endwert der hochzählenden Zahl), sonst zweizeilig
            bf = next((self.fonts.get("display", z) for z in (190, 170, 150, 130, 112, 96, 84, 74, 66)
                       if self.fonts.get("display", z).measureText(d["big"]) <= CW), None)
            L["big_lines"] = 1 if bf else len(wrap(self.fonts.get("display", 66), d["big"], CW))
            L["big_font"] = bf or self.fonts.get("display", 66)
            blocks += L["big_font"].getSize() * (1.15 + 1.1 * (L["big_lines"] - 1)) + 30
        lf = self.fonts.get("semi", 34)
        L["bars_above"] = bool(L["bars"]) and max(lf.measureText(str(b.get("label", ""))) for b in L["bars"]) + 24 > CW * 0.34
        L["bar_h"] = 118 if L["bars_above"] else 96
        bars_h = len(L["bars"]) * L["bar_h"] + (20 if L["bars"] else 0)
        blocks += bars_h
        by = f"– {d['by']}" if d.get("by") and d.get("status") in ("umstritten", "meinung") else ""
        src_h = len(src_lines) * 40 + (30 if src_lines else 0)
        byf = self.fonts.get("semi", 36)
        by_lines = wrap(byf, by, CW)[:2] if by else []
        by_h = 24 + 48 * len(by_lines) if by else 0
        room = CONTENT_BOTTOM - SAFE_T - 110 - blocks - src_h - by_h
        tf, tl, tlh = fit(self.fonts, "semi", d.get("text", ""), CW, max(room, 200), (66, 60, 56, 52, 48, 44, 40, 36))
        total = blocks + len(tl) * tlh + by_h + src_h
        y = SAFE_T + 110 + max(0, (CONTENT_BOTTOM - SAFE_T - 110 - total) / 2)
        L["badge_y"] = y
        y += 90
        if L["big"]:
            L["big_y"] = y + L["big_font"].getSize() * 0.9
            y += L["big_font"].getSize() * (1.15 + 1.1 * (L["big_lines"] - 1)) + 30
        if L["bars"]:
            L["bars_y"] = y
            y += bars_h
        L["text_font"] = tf
        L["text"] = place(tf, tl, X0, y + tf.getSize(), tlh)
        y += len(tl) * tlh
        L["by_font"] = byf
        L["by"] = [(" ".join(ln), y + 50 + 48 * n) for n, ln in enumerate(by_lines)]
        y += by_h
        L["src_font"] = sf
        L["src"] = [(" ".join(ln), y + 30 + 40 * (n + 1)) for n, ln in enumerate(src_lines)]
        return L

    def _bars(self, P: Painter, L: dict, local: float) -> None:
        """Balken wachsen gestaffelt; lange Bezeichnungen stehen über dem Balken."""
        bars = L["bars"]
        vals = [abs(float(b.get("value") or 0)) for b in bars]
        mx = max(vals) or 1
        lf = self.fonts.get("semi", 34)
        vf = self.fonts.get("bold", 34)
        above = L["bars_above"]
        label_w = 0 if above else max(lf.measureText(str(b.get("label", ""))) for b in bars) + 24
        track = CW - label_w
        for n, b in enumerate(bars):
            y = L["bars_y"] + n * L["bar_h"]
            e = ease_out(prog(local, 0.35 + n * 0.15, 0.8))
            a = ease_out(prog(local, 0.3 + n * 0.15, 0.3))
            lab = str(b.get("label", ""))
            while lab and lf.measureText(lab) > CW:
                lab = lab[:-2] + "…"
            if above:
                P.text(lab, X0, y + 30, lf, cards.FG, a)
                y += 44
            else:
                P.text(lab, X0, y + 50, lf, cards.FG, a)
            P.rrect(X0 + label_w, y + 12, track, 54, 12, cards.LINE, 0.5 * a)
            bw = max(14, track * vals[n] / mx) * e
            P.rrect(X0 + label_w, y + 12, bw, 54, 12, self.accent, a)
            v = float(b.get("value") or 0)
            shown = str(b.get("shown") or fmt_num(v, 0 if v.is_integer() else 1, True))
            sw = vf.measureText(shown)
            inside = bw - sw - 24 > 0
            x = X0 + label_w + (bw - sw - 16 if inside else bw + 14)
            P.text(shown, x, y + 52, vf, cards.BG if inside else cards.FG, prog(local, 0.75 + n * 0.15, 0.3))

    def _caption(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        # Arbeitstitel als Kontext oben, darunter große Untertitel, Wort für Wort
        tf = self.fonts.get("semi", 34)
        key = ("caption_title",)
        if key not in self._layout_cache:
            self._layout_cache[key] = wrap(tf, self.r.get("title", ""), CW)[:2]
        ty = SAFE_T + 120
        a0 = 0.8 * ease_out(prog(local, 0.0, 0.4))
        P.rrect(X0, ty - 4, 8, 44 * len(self._layout_cache[key]) - 4, 4, self.accent, a0)
        for n, ln in enumerate(self._layout_cache[key]):
            P.text(" ".join(ln), X0 + 28, ty + 32 + n * 44, tf, cards.MUTED, a0)
        self._part_sources(P, sc, t)
        cue = self._cue(self.big_cues, sc, t)
        if cue is None:
            return
        f = self.fonts.get("display", 84)
        lh = 84 * 1.18
        lines = [[cue.words[i].text for i in ln] for ln in cue.lines]
        top = 860 - len(lines) * lh / 2 + 84
        placed = place(f, lines, X0, top, lh)
        out = 1 - ease_in_out(prog(t, cue.end - 0.12, 0.12))
        for pw in placed:
            w = cue.words[pw.i]
            e = ease_out(prog(t, w.start - 0.06, 0.18))
            current = w.start <= t < max(w.end, w.start + 0.15)
            P.word(pw, f, self.accent if current else cards.FG, e * out, dy=18 * (1 - e), scale=0.9 + 0.1 * e)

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
        line = wrap(f, "Quelle: " + " · ".join(names), CW)[0]
        a = 0.9 * ease_out(prog(t, cur.start, 0.5)) * (1 - prog(t, cur.end + 0.1, 0.2))
        P.text(" ".join(line), X0, CONTENT_BOTTOM, f, cards.MUTED, a)

    def _verdict_layout(self, d: dict) -> dict:
        rating = (d.get("rating") or "").strip()
        sf_ = next((self.fonts.get("display", z) for z in (64, 58, 52, 46, 40) if self.fonts.get("display", z).measureText(rating.upper()) + 64 <= CW - 20),
                   self.fonts.get("display", 40))
        y = SAFE_T + 150
        cf, cl, clh = fit(self.fonts, "semi", f"„{claim_text(d.get('claim', ''))}“", CW, 400, (64, 58, 52, 46, 42, 38, 34))
        claim = place(cf, cl, X0, y + 60 + cf.getSize(), clh)
        y_st = y + 60 + len(cl) * clh + 90  # Mitte des Stempels
        top = y_st + 110
        sf, sl, slh = fit(self.fonts, "regular", d.get("summary", ""), CW, CONTENT_BOTTOM - top, (44, 40, 36, 33, 30))
        return {"y": y, "cf": cf, "claim": claim, "stamp_font": sf_, "y_st": y_st, "sf": sf, "summ": place(sf, sl, X0, top + sf.getSize(), slh)}

    def _verdict(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        d = sc.data
        key = ("verdict",)
        if key not in self._layout_cache:
            self._layout_cache[key] = self._verdict_layout(d)
        L = self._layout_cache[key]
        P.text("DIE BEHAUPTUNG", X0, L["y"] + 30, self.fonts.get("bold", 32), cards.MUTED, ease_out(prog(local, 0.05, 0.3)))
        for pw in L["claim"]:
            e = ease_out(prog(local, 0.2 + pw.i * 0.04, 0.4))
            P.word(pw, L["cf"], cards.FG, e, dy=20 * (1 - e))
        rating = (d.get("rating") or "").strip()
        rgb = cards.RATINGS.get(rating.lower(), (150, 150, 160))
        t_st = 0.4 + min(len(L["claim"]), 40) * 0.04 + 0.3
        e = prog(local, t_st, 0.45)
        if e > 0 and rating:
            # Stempel: fällt mit leichter Drehung auf die Fläche
            f = L["stamp_font"]
            label = rating.upper()
            w, h = f.measureText(label) + 64, f.getSize() * 1.85
            s = 1.35 - 0.35 * ease_out(e)
            a = clamp(e * 3)
            P.c.save()
            P.c.translate(X0 + 10 + w / 2, L["y_st"])
            P.c.rotate(-3 - 5 * (1 - ease_out(e)))
            P.c.scale(s, s)
            P.rrect(-w / 2, -h / 2, w, h, 18, rgb, 0.18 * a)
            P.rrect(-w / 2, -h / 2, w, h, 18, rgb, a, stroke=6)
            P.text(label, -w / 2 + 32, f.getSize() * 0.36, f, rgb, a)
            P.c.restore()
        for pw in L["summ"]:
            k = ease_out(prog(local, t_st + 0.5 + min(pw.i, 60) * 0.02, 0.4))
            P.word(pw, L["sf"], cards.FG, 0.92 * k, dy=16 * (1 - k))

    def _end(self, P: Painter, sc: Scene, local: float, t: float) -> None:
        key = ("end",)
        if key not in self._layout_cache:
            pf = self.fonts.get("semi", 44)
            pts = []
            y = SAFE_T + 230
            for p in (self.r.get("open_points") or [])[:3]:  # nicht der interne Prüfhinweis (caveat) wie im Carousel-Ersatz
                lines = wrap(pf, p, CW - 50)[:4]
                pts.append((place(pf, lines, X0 + 50, y + 44, 56), y))
                y += len(lines) * 56 + 34
            srcs = self.r.get("sources") or {}
            names = list(dict.fromkeys(srcs[u]["name"] for u in G.used_sources(self.r, srcs)))
            nf = self.fonts.get("regular", 32)
            name_lines = wrap(nf, " · ".join(names[:12]), CW)[:3]
            self._layout_cache[key] = (pf, pts, y, nf, name_lines)
        pf, pts, y, nf, name_lines = self._layout_cache[key]
        hf = self.fonts.get("bold", 52)
        e0 = ease_out(prog(local, 0.05, 0.4))
        if pts:
            P.text("Was noch offen ist", X0, SAFE_T + 160, hf, cards.FG, e0)
        for n, (placed, py) in enumerate(pts):
            e = ease_out(prog(local, 0.4 + n * 0.5, 0.45))
            P.c.save()
            P.c.translate(-30 * (1 - e), 0)
            P.rrect(X0, py + 14, 18, 18, 9, self.accent, e)
            for pw in placed:
                P.word(pw, pf, cards.FG, e)
            P.c.restore()
        y2 = max(y + 40, 900) if pts else 700
        e1 = ease_out(prog(local, 0.4 + len(pts) * 0.5, 0.5))
        P.rrect(X0, y2, CW * e1, 3, 1.5, cards.LINE, 1)
        P.text("Quellen in der Beschreibung", X0, y2 + 80, self.fonts.get("bold", 44), self.accent, e1)
        for n, ln in enumerate(name_lines):
            P.text(" ".join(ln), X0, y2 + 140 + n * 46, nf, cards.MUTED, ease_out(prog(local, 0.6 + len(pts) * 0.5 + n * 0.15, 0.4)))


# ---------------------------------------------------------------- Rendern
def render(result: dict, profile: cards.Profile, out_path: Path, voice: str | None, speed: float = 1.0, on_progress=None) -> dict:
    """Video erzeugen → {seconds, frames, voice}. on_progress(0..1) wird regelmäßig aufgerufen."""
    import skia

    def tick(x: float) -> None:
        if on_progress:
            on_progress(clamp(x))

    parts, pcm, total = synthesize(result, voice, speed, on_progress=lambda x: tick(0.25 * x))
    vid = Video(result, profile, parts, total)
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


def poster(result: dict, profile: cards.Profile, t: float | None = None) -> bytes:
    """Einzelbild (PNG) zu Zeitpunkt t ohne Stimme – für Tests und Vorschau."""
    import skia

    parts, _, total = synthesize(result, None)
    vid = Video(result, profile, parts, total)
    surface = skia.Surface(W, H)
    vid.frame(surface.getCanvas(), vid.duration / 2 if t is None else t)
    return bytes(surface.makeImageSnapshot().encodeToData())


# ---------------------------------------------------------------- Job
def video_path(output_id: int) -> Path:
    return VIDEO_DIR / f"{output_id}.mp4"


def settings_of(cfg) -> tuple[cards.Profile, str, float]:
    return (cards.Profile(handle=cfg.creator_handle or "", accent=cards.hex_rgb(cfg.creator_accent)),
            cfg.creator_voice or "thorsten", float(cfg.creator_speech_rate or 1.0))


def state(x, cfg) -> dict:
    """Videostatus für die API; `stale` = Inhalt, Profil oder Stimme seitdem geändert."""
    v = dict(x.video or {})
    if not v:
        return {"status": "none"}
    if v.get("status") == "done":
        profile, voice, speed = settings_of(cfg)
        v["stale"] = v.get("hash") != content_hash(x.result or {}, profile, voice if v.get("voice") else None, speed)
        if not video_path(x.id).exists():
            v = {"status": "none"}
    return v


async def render_output(output_id: int, with_voice: bool = True) -> None:
    """Job: Video zu einem Creator-Ergebnis rendern; Fortschritt alle ~2 s in creator_outputs.video."""
    import asyncio
    from datetime import UTC, datetime

    from app.db.models import CreatorOutput, LlmSettings
    from app.db.session import SessionLocal

    async with SessionLocal() as s:
        x = await s.get(CreatorOutput, output_id)
        cfg = await s.get(LlmSettings, 1)
        if x is None or not x.result:
            return
        result = dict(x.result)
        profile, voice, speed = settings_of(cfg)
        voice_used = voice if with_voice else None
        h = content_hash(result, profile, voice_used, speed)
        base = {"requested": (x.video or {}).get("requested"), "voice": voice_used, "speed": speed, "hash": h}
        x.video = {**base, "status": "running", "progress": 0.0}
        await s.commit()

    progress = {"v": 0.0}
    loop_done = asyncio.Event()

    async def report() -> None:
        last = -1.0
        while not loop_done.is_set():
            try:
                await asyncio.wait_for(loop_done.wait(), timeout=2.0)
            except TimeoutError:
                pass
            if progress["v"] != last and not loop_done.is_set():
                last = progress["v"]
                async with SessionLocal() as s2:
                    y = await s2.get(CreatorOutput, output_id)
                    if y is not None and (y.video or {}).get("status") == "running":
                        y.video = {**y.video, "progress": round(last, 3)}
                        await s2.commit()

    reporter = asyncio.create_task(report())
    try:
        info = await asyncio.to_thread(render, result, profile, video_path(output_id), voice_used, speed, lambda p: progress.__setitem__("v", p))
        final = {**base, "status": "done", "progress": 1.0, **info, "size": video_path(output_id).stat().st_size,
                 "finished": datetime.now(UTC).isoformat(timespec="seconds")}
    except Exception as e:  # noqa: BLE001 – Status für die App, Details im Log
        log.exception("video %s failed", output_id)
        final = {**base, "status": "error", "error": f"{type(e).__name__}: {str(e)[:200]}"}
    finally:
        loop_done.set()
        await reporter
    async with SessionLocal() as s:
        x = await s.get(CreatorOutput, output_id)
        if x is not None:
            x.video = final
            await s.commit()
