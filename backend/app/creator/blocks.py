"""Bausteine für den Storyboard-Modus des animierten Videos (creator/storyboard.py legt fest, welcher wann erscheint).

Jeder Baustein zeichnet sich in die Inhaltsfläche des Formats (Video.g: x0…x1, ct…cb) und animiert sich anhand seiner
lokalen Zeit selbst: Aufbau in den ersten ~2 Sekunden, danach leise Dauerbewegung (Pulsieren, Schweben, Kamerafahrt),
damit auch längere Einstellungen nicht stehen. Hochformat stapelt, Querformat teilt die Fläche (Grafik | Text).

Alle Werte kommen aus dem geprüften Storyboard bzw. der Datenbank; hier wird nur gezeichnet – keine abgeleiteten
Zahlen (Differenzen, Achsenwerte) im Bild, nur die geprüften.
"""
from __future__ import annotations

import math

from app.creator import cards
from app.creator import geo
from app.creator import parties
from app.creator.video import (Painter, clamp, count_parts, ease_back, ease_in_out, ease_out, fit, fmt_num, name_list, nb,
                               place, prog, wrap)

PALETTE = [(224, 162, 58), (92, 140, 214), (110, 186, 140), (206, 120, 168), (150, 150, 168), (214, 176, 96), (120, 200, 210), (190, 110, 90)]
PAPER, INK = (240, 236, 228), (28, 30, 36)
PANEL = (38, 42, 53)
STOP = {"der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "und", "oder", "ist", "sind", "war", "wird",
        "werden", "hat", "haben", "am", "im", "in", "an", "auf", "zu", "zum", "zur", "mit", "von", "vom", "für", "bei", "aus", "als", "es", "sich",
        "nicht", "auch", "nur", "so", "wie", "dass", "noch"}


def _palette(v, n: int) -> tuple:
    return v.accent if n == 0 else PALETTE[n % len(PALETTE)]


def _shown(it: dict) -> str:
    if it.get("shown"):
        return nb(str(it["shown"]))
    val = float(it.get("value") or 0)
    return fmt_num(val, 0 if val.is_integer() else 1, True)


def party_items(items: list[dict]) -> tuple[list[dict], list | None]:
    """Nur Parteien → reale Reihenfolge (Sitzordnung) und Parteifarben, sonst unverändert und None."""
    items, ok = parties.ordered(items)
    return items, ([parties.color(str(it.get("label", ""))) for it in items] if ok else None)


def _mix(a, b, k: float) -> tuple:
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b, strict=True))


# ---------------------------------------------------------------- Bewegung und Effekte
def spring(x: float, freq: float = 10.0, damp: float = 6.0) -> float:
    """0 → 1 mit gedämpftem Nachschwingen; x = Sekunden seit Start."""
    if x <= 0:
        return 0.0
    return 1 - math.exp(-damp * x) * math.cos(freq * x)


def bump(x: float, dur: float = 0.35) -> float:
    """Kurzer Ausschlag 0 → 1 → 0 (für „Landen“ einer Zahl)."""
    if x <= 0 or x >= dur:
        return 0.0
    return math.sin(math.pi * x / dur)


def blur(P: Painter, sigma: float):
    return P.skia.MaskFilter.MakeBlur(P.skia.kNormal_BlurStyle, max(0.5, sigma))


def glow_circle(P: Painter, x: float, y: float, r: float, rgb, a: float, sigma: float) -> None:
    if a <= 0.003 or r <= 0:
        return
    P.c.drawCircle(x, y, r, P.skia.Paint(AntiAlias=True, Color=P.color(rgb, a), MaskFilter=blur(P, sigma)))


def glow_text(P: Painter, s: str, x: float, y: float, font, rgb, a: float, sigma: float) -> None:
    if a <= 0.003 or not s:
        return
    P.c.drawString(s, x, y, font, P.skia.Paint(AntiAlias=True, Color=P.color(rgb, a), MaskFilter=blur(P, sigma)))


def halo(P: Painter, x: float, y: float, r: float, rgb, a: float) -> None:
    """Weicher Lichtfleck (radialer Verlauf) hinter einem Element."""
    if a <= 0.003 or r <= 0:
        return
    sk = P.skia
    P.c.drawCircle(x, y, r, sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeRadial(sk.Point(x, y), r, [P.color(rgb, a), P.color(rgb, 0)])))


def ring(P: Painter, x: float, y: float, r: float, rgb, a: float, width: float) -> None:
    if a <= 0.003 or r <= 0:
        return
    P.c.drawCircle(x, y, r, P.skia.Paint(AntiAlias=True, Color=P.color(rgb, a), Style=P.skia.Paint.kStroke_Style, StrokeWidth=width))


def burst(P: Painter, cx: float, cy: float, r0: float, r1: float, e: float, rgb, width: float, n: int = 14, rot: float = 0.3) -> None:
    """Strahlenkranz beim „Landen“: Linien schießen nach außen und verglühen."""
    if e <= 0 or e >= 1:
        return
    head, tail = ease_out(clamp(e / 0.7)), ease_out(clamp((e - 0.25) / 0.75))
    p = P.skia.Paint(AntiAlias=True, Color=P.color(rgb, 0.9 * (1 - e)), StrokeWidth=width, StrokeCap=P.skia.Paint.kRound_Cap)
    for k in range(n):
        ang = rot + 2 * math.pi * k / n
        ca, sa = math.cos(ang), math.sin(ang)
        ra, rb = r0 + (r1 - r0) * tail, r0 + (r1 - r0) * head
        if rb - ra > 0.5:
            P.c.drawLine(cx + ca * ra, cy + sa * ra, cx + ca * rb, cy + sa * rb, p)


def rise(P: Painter, pw, font, rgb, e: float, a: float = 1.0) -> None:
    """Wort steigt aus einer Maske an seiner Zeile auf."""
    if e <= 0.001 or a <= 0.003:
        return
    s = font.getSize()
    P.c.save()
    P.c.clipRect(P.skia.Rect.MakeLTRB(pw.x - s * 0.3, pw.y - s * 1.08, pw.x + pw.w + s * 0.3, pw.y + s * 0.34))
    P.text(pw.word, pw.x, pw.y + s * 1.25 * (1 - ease_out(e)), font, rgb, a * clamp(e * 2.5))
    P.c.restore()


def marker(P: Painter, x: float, y: float, w: float, font, e: float, rgb, a: float = 0.42) -> None:
    """Textmarker hinter einem Wort/Satzteil (y = Grundlinie), wischt von links nach rechts."""
    if e <= 0.001:
        return
    s = font.getSize()
    P.c.save()
    P.c.translate(x, y)
    P.c.skew(-0.12, 0)
    P.rrect(-s * 0.08, -s * 0.8, (w + s * 0.16) * ease_in_out(e), s * 1.0, s * 0.14, rgb, a)
    P.c.restore()


def odometer(P: Painter, s: str, x: float, y: float, font, rgb, e: float, a: float = 1.0) -> float:
    """Zahl rollt wie ein Zählwerk ein (e 0 → 1), Ziffern rasten von links nach rechts ein; andere Zeichen blenden
    ein. x, y = Grundlinie links. → Breite."""
    if a <= 0.003:
        return font.measureText(s)
    digits = [i for i, ch in enumerate(s) if ch.isdigit()]
    nd = len(digits)
    size = font.getSize()
    lh = size * 1.05
    cx = x
    sk = P.skia
    for i, ch in enumerate(s):
        w = font.measureText(ch)
        if ch.isdigit():
            k = digits.index(i)
            ek = ease_out(clamp((e - 0.35 * k / max(1, nd)) / 0.65))
            turns = 1 + (nd - 1 - k) // 2
            pos = (int(ch) + 10 * turns) * ek
            d0 = int(math.floor(pos)) % 10
            frac = pos - math.floor(pos)
            P.c.save()
            P.c.clipRect(sk.Rect.MakeLTRB(cx - size * 0.1, y - size * 0.98, cx + w + size * 0.1, y + size * 0.26))
            for d, off in ((d0, -frac * lh), ((d0 + 1) % 10, (1 - frac) * lh)):
                dw = font.measureText(str(d))
                P.text(str(d), cx + (w - dw) / 2, y + off, font, rgb, a * clamp(e * 4))
            P.c.restore()
        else:
            P.text(ch, cx, y, font, rgb, a * ease_out(clamp(e * 1.6 - 0.3)))
        cx += w
    return cx - x


def initials(name: str) -> str:
    parts = [p for p in name.replace("-", " ").split() if p[:1].isalpha() and p.lower() not in ("von", "van", "de", "der", "zu")]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper() if parts else "?"


def _poly(P: Painter, pts: list[tuple[float, float]]):
    p = P.skia.Path()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    return p


# ---------------------------------------------------------------- Rahmen: Überschrift und Quelle
def frame_area(v, P: Painter, b: dict, local: float) -> tuple[float, float]:
    """Überschrift oben (steigt aus der Maske, Akzentbalken wächst), Quelle unten → (Oberkante, Unterkante)."""
    g = v.g
    top, bottom = g.ct, g.cb
    if b.get("title"):
        f = v.fonts.get("bold", 42)
        lines = wrap(f, b["title"], g.cw - g.u(30))[:2]
        lh = f.getSize() * 1.2
        bar = ease_out(prog(local, 0.0, 0.35))
        P.rrect(g.x0, top + g.u(4), g.u(8), (lh * len(lines) - g.u(6)) * bar, g.u(4), v.accent, 1)
        placed = place(f, lines, g.x0 + g.u(28), top + f.getSize() * 0.95, lh)
        for pw in placed:
            rise(P, pw, f, cards.FG, prog(local, 0.08 + pw.i * 0.04, 0.4))
        top += lh * len(lines) + g.u(44)
    srcs = v.r.get("sources") or {}
    names = list(dict.fromkeys(srcs[x]["name"] for x in b.get("refs") or [] if x in srcs))
    if b.get("block") == "coverage":
        names = ["eigene Auswertung von Parallax"]
    if names and b.get("block") not in ("headlines", "highlight"):
        f = v.fonts.get("regular", 28)
        line = name_list(f, names, g.cw, 1, prefix="Quelle: ")[0]
        P.text(line, g.x0, bottom, f, cards.MUTED, 0.9 * ease_out(prog(local, 0.6, 0.4)))
        bottom -= g.u(56)
    return top, bottom


def _wide(g) -> bool:
    return g.w > g.h * 1.2


def _label_block(v, P: Painter, text: str, x: float, y: float, w: float, local: float, t0: float, size: float = 50,
                 center: bool = False, rgb=None, max_lines: int = 3) -> float:
    """Erklärender Text, Wort für Wort aus der Maske. y = Oberkante → Höhe."""
    if not text:
        return 0.0
    f = v.fonts.get("semi", size)
    lines = wrap(f, text, w)[:max_lines]
    lh = f.getSize() * 1.24
    for pw in place(f, lines, x, y + f.getSize(), lh, w, center=center):
        rise(P, pw, f, rgb or cards.FG, prog(local, t0 + pw.i * 0.045, 0.4))
    return len(lines) * lh


# ---------------------------------------------------------------- Kernsatz
def kinetic(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Kernsatz groß, in drei Spielarten (je nach Position im Storyboard): Wörter steigen aus Masken, schlagen einzeln
    ein oder schieben sich zeilenweise von den Seiten herein. Schlüsselwörter bekommen einen Textmarker; dahinter
    schwebt das Schlüsselwort riesig als Umriss."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    style = ("rise", "punch", "stack")[int(b.get("_i", 0)) % 3]
    key = ("kin", id(b))
    if key not in v._layout_cache:
        f, lines, lh = fit(v.fonts, "display", b.get("text", ""), g.cw, (bottom - top) * 0.78, (150, 136, 124, 112, 100, 92, 84, 76, 68, 60, 54))
        y0 = top + (bottom - top - len(lines) * lh) / 2 + f.getSize() * 0.88
        placed = place(f, lines, g.x0, y0, lh, g.cw, center=style == "punch")
        words = [pw.word.strip(".,;:!?„“\"()") for pw in placed]
        hot = {pw.i for pw, w in zip(placed, words, strict=True) if any(ch.isdigit() for ch in w)}
        if not hot:
            cand = [pw.i for pw, w in zip(placed, words, strict=True) if w.lower() not in STOP and len(w) > 2]
            hot = {cand[-1]} if cand else {placed[-1].i}
        echo = max((words[i] for i in hot), key=len)
        v._layout_cache[key] = (f, placed, lh, hot, echo)
    f, placed, lh, hot, echo = v._layout_cache[key]
    sk = P.skia
    # Umriss-Echo im Hintergrund, driftet langsam
    ef = v.fonts.get("display", 420)
    ew = ef.measureText(echo)
    drift = g.u(120) * local / 4
    ea = 0.07 * ease_out(prog(local, 0.0, 0.8))
    if ea > 0.003:
        P.c.drawString(echo, g.x0 + g.cw - ew * 0.75 - drift, (top + bottom) / 2 + ef.getSize() * 0.35, ef,
                       sk.Paint(AntiAlias=True, Color=P.color(cards.FG, ea), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(3)))
    n = len(placed)
    step = 0.065 if style == "rise" else 0.1
    done = 0.1 + n * step + 0.3
    for pw in placed:
        if pw.i in hot:
            marker(P, pw.x, pw.y, pw.w, f, prog(local, done + 0.1, 0.45), v.accent, 0.35)
    for pw in placed:
        rgb = v.accent if pw.i in hot and local < done + 0.1 else cards.FG
        if pw.i in hot and local >= done + 0.1:
            rgb = _mix(v.accent, cards.FG, ease_out(prog(local, done + 0.1, 0.4)))
        if style == "rise":
            rise(P, pw, f, rgb, prog(local, 0.1 + pw.i * step, 0.45))
        elif style == "punch":
            e = prog(local, 0.1 + pw.i * step, 0.28)
            if e <= 0:
                continue
            sc = 1.0 + 0.7 * (1 - ease_out(e))
            if pw.i in hot:
                glow_text(P, pw.word, pw.x, pw.y, f, v.accent, 0.5 * bump(local - 0.1 - pw.i * step, 0.6), g.u(18))
            P.word(pw, f, rgb, clamp(e * 2), scale=sc)
        else:
            line_no = round((pw.y - placed[0].y) / lh)
            side = -1 if line_no % 2 == 0 else 1
            x = spring(local - 0.1 - line_no * 0.22)
            P.c.save()
            P.c.translate(side * g.w * 0.6 * (1 - x), 0)
            P.word(pw, f, rgb, clamp(x * 3))
            P.c.restore()
    last = placed[-1]
    u = ease_in_out(prog(local, done, 0.5))
    x_line = g.x0 if style != "punch" else g.x0 + (g.cw - g.cw * 0.3) / 2
    P.rrect(x_line, last.y + lh * 0.3, g.cw * 0.3 * u, g.u(10), g.u(5), v.accent, 1)


# ---------------------------------------------------------------- Zahlen
def number(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Große Zahl rollt wie ein Zählwerk ein, landet mit Strahlenkranz und Druckwelle; Lichthof dahinter pulsiert;
    Bedeutung steigt darunter Wort für Wort auf."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    val = nb(b.get("value", ""))
    lf = v.fonts.get("semi", 54)
    lab = wrap(lf, b.get("label", ""), g.cw * 0.92)[:3]
    lab_h = len(lab) * lf.getSize() * 1.24
    avail = bottom - top - lab_h - g.u(70)
    f = next((v.fonts.get("display", z) for z in (400, 360, 320, 280, 240, 210, 180, 150, 130, 112, 96)
              if v.fonts.get("display", z).measureText(val) <= g.cw * 0.94 and v.fonts.get("display", z).getSize() * 1.0 <= avail),
             v.fonts.get("display", 96))
    w = f.measureText(val)
    block = f.getSize() * 0.92 + g.u(70) + lab_h
    y = top + (bottom - top - block) / 2 + f.getSize() * 0.86
    cx, cy = g.x0 + g.cw / 2, y - f.getSize() * 0.36
    t_land = 1.35
    halo(P, cx, cy, max(w, f.getSize()) * (0.75 + 0.05 * math.sin(local * 2.2)), v.accent, 0.20 * ease_out(prog(local, 0.1, 0.8)))
    for k in range(2):
        e = prog(local, t_land - 0.05 + k * 0.18, 1.1)
        if 0 < e < 1:
            ring(P, cx, cy, w * 0.45 + g.cw * 0.5 * ease_out(e), v.accent, 0.45 * (1 - e), g.u(10) * (1 - e) + g.u(2))
    burst(P, cx, cy, w * 0.55, w * 0.55 + g.u(220), prog(local, t_land - 0.05, 0.7), v.accent, g.u(6), 16)
    sc = 1 + 0.08 * bump(local - t_land, 0.4)
    P.c.save()
    P.c.translate(cx, cy)
    P.c.scale(sc, sc)
    e = ease_out(prog(local, 0.1, t_land - 0.1))
    if count_parts(val):
        odometer(P, val, -w / 2, f.getSize() * 0.36, f, v.accent, e, ease_out(prog(local, 0.05, 0.25)))
    else:
        P.text(val, -w / 2, f.getSize() * 0.36, f, v.accent, e)
    P.c.restore()
    u = ease_in_out(prog(local, t_land - 0.2, 0.6))
    P.rrect(cx - w * 0.5 * u, y + g.u(34), w * u, g.u(8), g.u(4), v.accent, 0.8)
    _label_block(v, P, b.get("label", ""), g.x0 + g.cw * 0.04, y + g.u(70), g.cw * 0.92, local, 0.7, 54, center=True)


def compare(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Zwei bis drei Werte nebeneinander: Säulen wachsen federnd, Zählwerke laufen mit; eine gestrichelte Linie in Höhe
    des größten Werts zeigt den Abstand der übrigen (nur als Fläche, ohne errechnete Zahl)."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:3]
    if len(items) < 2:
        return
    items, pcol = party_items(items)
    n = len(items)
    vals = [abs(float(it.get("value") or 0)) for it in items]
    mx = max(vals) or 1
    cap_h = _label_h(v, b.get("label", ""), g.cw, 44, 2)
    lf = v.fonts.get("semi", 44)
    lab_lines = [wrap(lf, str(it.get("label", "")), g.cw / n - g.u(30))[:2] for it in items]
    lab_h = max(len(x) for x in lab_lines) * lf.getSize() * 1.2 + g.u(24)
    vf = next((v.fonts.get("display", z) for z in (150, 130, 112, 96, 84, 72, 60)
               if max(v.fonts.get("display", z).measureText(_shown(it)) for it in items) <= g.cw / n - g.u(30)), v.fonts.get("display", 60))
    base = bottom - cap_h - lab_h - (g.u(30) if cap_h else 0)
    top_y = top + vf.getSize() * 1.25
    col_w = g.cw / n
    bw = min(col_w * 0.52, g.u(260))
    full = base - top_y
    tops = []
    for i, it in enumerate(items):
        cx = g.x0 + col_w * (i + 0.5)
        grow = spring(local - 0.25 - i * 0.18, 8, 5)
        h = max(g.u(16), full * vals[i] / mx) * max(0.0, grow)
        rgb = pcol[i] if pcol else (v.accent if vals[i] == mx else PALETTE[(i + 1) % len(PALETTE)])
        P.rrect(cx - bw / 2, base - full, bw, full, g.u(18), cards.LINE, 0.25 * ease_out(prog(local, 0.1, 0.4)))
        if h > 0:
            P.c.save()
            P.c.clipRect(sk.Rect.MakeLTRB(cx - bw / 2 - g.u(40), top - g.u(200), cx + bw / 2 + g.u(40), base))
            glow_circle(P, cx, base - h, bw * 0.4, rgb, 0.25 * ease_out(prog(local, 0.3, 0.6)), g.u(30))
            P.c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(cx - bw / 2, base - h, bw, h + g.u(18)), g.u(18), g.u(18)),
                          sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeLinear([sk.Point(0, base - h), sk.Point(0, base)],
                                                                                         [P.color(rgb), P.color(_mix(rgb, cards.BG, 0.45))])))
            if pcol and parties.is_dark(rgb):
                P.rrect(cx - bw / 2, base - h, bw, h + g.u(18), g.u(18), (205, 205, 212), 0.7, stroke=g.u(3))
            P.c.restore()
        tops.append(base - full * vals[i] / mx)
        s = _shown(it)
        sw = vf.measureText(s)
        e = ease_out(prog(local, 0.25 + i * 0.18, 1.1))
        yv = base - h - g.u(24)
        if count_parts(s):
            odometer(P, s, cx - sw / 2, yv, vf, rgb, e, ease_out(prog(local, 0.2 + i * 0.18, 0.3)))
        else:
            P.text(s, cx - sw / 2, yv, vf, rgb, e)
        for k, ln in enumerate(lab_lines[i]):
            txt = " ".join(ln)
            P.text(txt, cx - lf.measureText(txt) / 2, base + g.u(24) + lf.getSize() * (1 + 1.2 * k), lf, cards.FG, ease_out(prog(local, 0.4 + i * 0.15, 0.4)))
    P.rrect(g.x0, base - g.u(2), g.cw * ease_out(prog(local, 0.05, 0.5)), g.u(4), 0, cards.LINE, 1)
    # Abstand zum größten Wert: gestrichelte Linie, pulsierende Fläche
    e = ease_out(prog(local, 1.4, 0.6))
    if e > 0:
        y_max = min(tops)
        P.c.drawLine(g.x0, y_max, g.x0 + g.cw * e, y_max, sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.6), StrokeWidth=g.u(3),
                                                                     PathEffect=sk.DashPathEffect.Make([g.u(16), g.u(12)], -local * g.u(30))))
        for i in range(n):
            if tops[i] - y_max > g.u(6):
                cx = g.x0 + col_w * (i + 0.5)
                P.rrect(cx - bw / 2, y_max, bw, tops[i] - y_max, g.u(10), cards.FG, e * (0.10 + 0.08 * math.sin(local * 4)))
                P.rrect(cx - bw / 2, y_max, bw, tops[i] - y_max, g.u(10), cards.FG, 0.5 * e, stroke=g.u(3))
    if cap_h:
        _label_block(v, P, b.get("label", ""), g.x0, bottom - cap_h, g.cw, local, 1.2, 44, max_lines=2)


def _label_h(v, text: str, w: float, size: float, max_lines: int) -> float:
    if not text:
        return 0.0
    f = v.fonts.get("semi", size)
    return len(wrap(f, text, w)[:max_lines]) * f.getSize() * 1.24


def bars(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Balkenvergleich: Hochformat waagerecht, Querformat als Säulen. Balken federn auf, Werte laufen an der Spitze
    mit, der größte bekommt einen Lichtschimmer; danach gleitet ein Glanzlicht über alle Balken."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    if not items:
        return
    items, pcol = party_items(items)
    vals = [abs(float(it.get("value") or 0)) for it in items]
    mx = max(vals) or 1
    n = len(items)
    vf = v.fonts.get("bold", 44)
    if _wide(g) and n <= 6:
        lf = v.fonts.get("semi", 38)
        col = g.cw / n
        bw = min(col * 0.56, g.u(200))
        labs = [wrap(lf, str(it.get("label", "")), col - g.u(20))[:2] for it in items]
        lab_h = max(len(x) for x in labs) * lf.getSize() * 1.2 + g.u(30)
        base = bottom - lab_h
        full = base - top - vf.getSize() * 1.6
        for k in range(4):
            yy = base - full * k / 3
            P.rrect(g.x0, yy, g.cw * ease_out(prog(local, 0.05 * k, 0.5)), g.u(2), 0, cards.LINE, 0.5 if k else 1)
        for i, it in enumerate(items):
            cx = g.x0 + col * (i + 0.5)
            grow = max(0.0, spring(local - 0.25 - i * 0.12, 7, 5))
            h = max(g.u(10), full * vals[i] / mx) * grow
            rgb = pcol[i] if pcol else (v.accent if vals[i] == mx else _mix(v.accent, cards.MUTED, 0.55))
            if vals[i] == mx and not pcol:
                glow_circle(P, cx, base - h, bw * 0.5, v.accent, 0.3 * ease_out(prog(local, 0.6, 0.5)), g.u(40))
            P.rrect(cx - bw / 2, base - h, bw, h, g.u(12), rgb, ease_out(prog(local, 0.2 + i * 0.12, 0.2)))
            if pcol and parties.is_dark(rgb):
                P.rrect(cx - bw / 2, base - h, bw, h, g.u(12), (205, 205, 212), 0.7, stroke=g.u(3))
            _sheen(P, cx - bw / 2, base - h, bw, h, local - 1.4 - i * 0.08, vertical=True)
            s = _shown(it)
            sw = vf.measureText(s)
            e = ease_out(prog(local, 0.25 + i * 0.12, 1.0))
            (odometer if count_parts(s) else _plain_text)(P, s, cx - sw / 2, base - h - g.u(20), vf, cards.FG, e, ease_out(prog(local, 0.4 + i * 0.12, 0.3)))
            for k, ln in enumerate(labs[i]):
                txt = " ".join(ln)
                P.text(txt, cx - lf.measureText(txt) / 2, base + g.u(16) + lf.getSize() * (1 + 1.2 * k), lf, cards.FG, ease_out(prog(local, 0.3 + i * 0.1, 0.4)))
        return
    lf = v.fonts.get("semi", 46)
    vf = v.fonts.get("bold", 50)
    above = max(lf.measureText(str(it.get("label", ""))) for it in items) + g.u(24) > g.cw * 0.34
    row = min(g.u(230 if above else 180), (bottom - top) / n)
    bh = min(g.u(100), row * (0.45 if above else 0.62))
    y0 = top + (bottom - top - row * n) / 2
    label_w = 0 if above else max(lf.measureText(str(it.get("label", ""))) for it in items) + g.u(24)
    track = g.cw - label_w
    for i, it in enumerate(items):
        y = y0 + i * row
        a = ease_out(prog(local, 0.15 + i * 0.12, 0.3))
        grow = max(0.0, spring(local - 0.3 - i * 0.12, 7, 5))
        lab = str(it.get("label", ""))
        if above:
            P.c.save()
            P.c.translate(-g.u(40) * (1 - a), 0)
            P.text(lab, g.x0, y + lf.getSize(), lf, cards.FG, a)
            P.c.restore()
            by = y + lf.getSize() * 1.45
        else:
            by = y + (row - bh) / 2
            P.text(lab, g.x0 - g.u(40) * (1 - a), by + bh / 2 + lf.getSize() * 0.36, lf, cards.FG, a)
        P.rrect(g.x0 + label_w, by, track, bh, g.u(14), cards.LINE, 0.45 * a)
        bw = max(g.u(14), track * vals[i] / mx) * grow
        top_bar = vals[i] == mx
        if top_bar and not pcol:
            glow_circle(P, g.x0 + label_w + bw, by + bh / 2, bh, v.accent, 0.35 * ease_out(prog(local, 0.8, 0.5)), g.u(30))
        fill = pcol[i] if pcol else (v.accent if top_bar else _mix(v.accent, cards.MUTED, 0.5))
        P.rrect(g.x0 + label_w, by, bw, bh, g.u(14), fill, a)
        if pcol and parties.is_dark(fill):
            P.rrect(g.x0 + label_w, by, bw, bh, g.u(14), (205, 205, 212), 0.7 * a, stroke=g.u(3))
        _sheen(P, g.x0 + label_w, by, bw, bh, local - 1.5 - i * 0.1)
        shown = _shown(it)
        sw = vf.measureText(shown)
        inside = track * vals[i] / mx - sw - g.u(28) > 0
        ink = cards.BG if not (pcol and parties.is_dark(fill)) else cards.FG
        x = g.x0 + label_w + (bw - sw - g.u(18) if inside else bw + g.u(16))
        e = ease_out(prog(local, 0.3 + i * 0.12, 1.0))
        (odometer if count_parts(shown) else _plain_text)(P, shown, x, by + bh / 2 + vf.getSize() * 0.36, vf, ink if inside else cards.FG, e,
                                                          prog(local, 0.45 + i * 0.12, 0.3))


def _plain_text(P: Painter, s: str, x: float, y: float, font, rgb, e: float, a: float = 1.0) -> float:
    P.text(s, x, y, font, rgb, a * e)
    return font.measureText(s)


def _sheen(P: Painter, x: float, y: float, w: float, h: float, k: float, vertical: bool = False) -> None:
    """Glanzlicht, das einmal über einen Balken gleitet (k = Sekunden seit Start)."""
    if not 0 < k < 0.8 or w <= 0 or h <= 0:
        return
    sk = P.skia
    e = ease_in_out(k / 0.8)
    P.c.save()
    P.c.clipRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(x, y, w, h), min(w, h) / 2.5, min(w, h) / 2.5), doAntiAlias=True)
    if vertical:
        yy = y + h - (h + h * 0.6) * e
        P.c.drawRect(sk.Rect.MakeXYWH(x, yy, w, h * 0.3), sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeLinear(
            [sk.Point(0, yy), sk.Point(0, yy + h * 0.3)], [P.color(cards.FG, 0), P.color(cards.FG, 0.35), P.color(cards.FG, 0)])))
    else:
        xx = x - w * 0.3 + (w * 1.3) * e
        P.c.drawRect(sk.Rect.MakeXYWH(xx, y, w * 0.25, h), sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeLinear(
            [sk.Point(xx, 0), sk.Point(xx + w * 0.25, 0)], [P.color(cards.FG, 0), P.color(cards.FG, 0.35), P.color(cards.FG, 0)])))
    P.c.restore()


def line(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Verlauf: Raster blendet ein, die Linie zeichnet sich mit leuchtendem Stift, Fläche füllt sich, Punkte springen
    auf; am Ende zeigt eine Sprechblase den höchsten Wert."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    if len(items) < 2:
        return
    vals = [float(it.get("value") or 0) for it in items]
    lo, hi = min(vals), max(vals)
    if lo > 0 and lo / (hi or 1) < 0.5:
        lo = 0.0
    else:
        lo -= (hi - lo) * 0.2 or abs(hi) * 0.1 or 1
    hi += (hi - lo) * 0.22 or 1
    xf = v.fonts.get("semi", 32)
    vf = v.fonts.get("bold", 38)
    x0, x1 = g.x0 + g.u(30), g.x1 - g.u(30)
    y0, y1 = top + g.u(100), bottom - g.u(70)
    pts = [(x0 + (x1 - x0) * i / max(1, len(items) - 1), y1 - (y1 - y0) * (val - lo) / (hi - lo)) for i, val in enumerate(vals)]
    for k in range(5):
        yy = y1 - (y1 - y0) * k / 4
        P.rrect(x0, yy, (x1 - x0) * ease_out(prog(local, 0.04 * k, 0.6)), g.u(2), 0, cards.LINE, 0.5 if k else 0.9)
    e = ease_in_out(prog(local, 0.35, 1.9))
    upto = e * (len(pts) - 1)
    k = min(int(upto), len(pts) - 1)
    frac = upto - k
    path = sk.Path()
    path.moveTo(*pts[0])
    for i in range(1, k + 1):
        path.lineTo(*pts[i])
    cur = pts[k] if k + 1 >= len(pts) else (pts[k][0] + (pts[k + 1][0] - pts[k][0]) * frac, pts[k][1] + (pts[k + 1][1] - pts[k][1]) * frac)
    path.lineTo(*cur)
    area = sk.Path(path)
    area.lineTo(cur[0], y1)
    area.lineTo(pts[0][0], y1)
    area.close()
    P.c.drawPath(area, sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeLinear(
        [sk.Point(0, y0), sk.Point(0, y1)], [P.color(v.accent, 0.42), P.color(v.accent, 0.0)])))
    P.c.drawPath(path, sk.Paint(AntiAlias=True, Color=P.color(v.accent, 0.5), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(14),
                                StrokeJoin=sk.Paint.kRound_Join, MaskFilter=blur(P, g.u(10))))
    P.c.drawPath(path, sk.Paint(AntiAlias=True, Color=P.color(v.accent), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(8),
                                StrokeCap=sk.Paint.kRound_Cap, StrokeJoin=sk.Paint.kRound_Join))
    if 0 < e < 1:  # Stift
        glow_circle(P, cur[0], cur[1], g.u(26), v.accent, 0.8, g.u(14))
        P.c.drawCircle(cur[0], cur[1], g.u(10), sk.Paint(AntiAlias=True, Color=P.color(cards.FG)))
    i_max = max(range(len(vals)), key=lambda i: vals[i])
    show_all = len(items) <= 5
    for i, (px, py) in enumerate(pts):
        reached = clamp((upto - i) * 3 + 1) if i <= upto + 0.001 else 0
        if reached <= 0:
            continue
        r = g.u(13) * ease_back(reached)
        P.c.drawCircle(px, py, r, sk.Paint(AntiAlias=True, Color=P.color(cards.BG)))
        P.c.drawCircle(px, py, r, sk.Paint(AntiAlias=True, Color=P.color(v.accent), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(5)))
        if (show_all or i in (0, len(pts) - 1)) and i != i_max:
            s = _shown(items[i])
            w = vf.measureText(s)
            P.text(s, min(max(px - w / 2, g.x0), g.x1 - w), py - g.u(30), vf, cards.FG, reached)
        if len(items) <= 6 or i % 2 == 0 or i == len(items) - 1:
            lab = str(items[i].get("label", ""))
            w = xf.measureText(lab)
            P.text(lab, min(max(px - w / 2, g.x0), g.x1 - w), y1 + g.u(50), xf, cards.MUTED, ease_out(prog(local, 0.2, 0.4)))
    # Sprechblase am Höchstwert
    t_c = 0.35 + 1.9 * (i_max / max(1, len(pts) - 1)) + 0.1
    c = spring(local - t_c, 9, 6)
    if c > 0:
        px, py = pts[i_max]
        s = _shown(items[i_max])
        bf = v.fonts.get("display", 64)
        bw, bh = bf.measureText(s) + g.u(48), bf.getSize() * 1.5
        bx = min(max(px - bw / 2, g.x0), g.x1 - bw)
        by = max(top, py - bh - g.u(56))
        P.c.save()
        P.c.translate(px, py - g.u(20))
        P.c.scale(max(0.01, c), max(0.01, c))
        P.c.translate(-px, -(py - g.u(20)))
        P.rrect(bx, by, bw, bh, g.u(18), v.accent, 1)
        P.c.drawPath(_poly(P, [(px - g.u(16), by + bh - 1), (px + g.u(16), by + bh - 1), (px, by + bh + g.u(22))]), sk.Paint(AntiAlias=True, Color=P.color(v.accent)))
        P.text(s, bx + g.u(24), by + bh / 2 + bf.getSize() * 0.36, bf, cards.BG, 1)
        P.c.restore()
        ring(P, px, py, g.u(20) + g.u(30) * ((local * 0.9) % 1), v.accent, 0.6 * (1 - (local * 0.9) % 1), g.u(3))


def donut(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Anteil als Ring: Skalenkranz dreht sich langsam, der Bogen fegt mit Leuchtspur herum, die Prozentzahl rollt mit;
    beim Einrasten federt der Bogen. Querformat: Ring links, Erklärung rechts."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    from app.creator.storyboard import first_number

    pct = clamp((first_number(b.get("value", "")) or 0.0) / 100)
    wide = _wide(g)
    if wide:
        r = min(g.cw * 0.22, (bottom - top) * 0.42)
        cx, cy = g.x0 + r + g.u(40), (top + bottom) / 2
        text_x, text_w = cx + r + g.u(120), g.x1 - (cx + r + g.u(120))
    else:
        lab_h = _label_h(v, b.get("label", ""), g.cw, 52, 3) + g.u(60)
        r = min(g.cw * 0.4, (bottom - top - lab_h) * 0.42)
        cx, cy = g.x0 + g.cw / 2, top + (bottom - top - lab_h) / 2 + g.u(10)
    sw = r * 0.2
    rect = sk.Rect.MakeLTRB(cx - r, cy - r, cx + r, cy + r)
    a0 = ease_out(prog(local, 0.0, 0.5))
    # Skalenkranz
    rot = local * 6
    tp = sk.Paint(AntiAlias=True, Color=P.color(cards.LINE, 0.9 * a0), StrokeWidth=g.u(3))
    for k in range(60):
        ang = math.radians(rot + k * 6)
        r0, r1 = r + sw * 0.75, r + sw * (0.95 if k % 5 else 1.25)
        P.c.drawLine(cx + math.cos(ang) * r0, cy + math.sin(ang) * r0, cx + math.cos(ang) * r1, cy + math.sin(ang) * r1, tp)
    P.c.drawArc(rect, 0, 360, False, sk.Paint(AntiAlias=True, Color=P.color(cards.LINE, 0.55 * a0), Style=sk.Paint.kStroke_Style, StrokeWidth=sw))
    e = ease_in_out(prog(local, 0.3, 1.5))
    snap = 1 + 0.18 * bump(local - 1.8, 0.45)
    sweep = 360 * pct * e
    if sweep > 0.1:
        P.c.drawArc(rect, -90, sweep, False, sk.Paint(AntiAlias=True, Color=P.color(v.accent, 0.55), Style=sk.Paint.kStroke_Style,
                                                      StrokeWidth=sw * snap * 1.3, MaskFilter=blur(P, g.u(16))))
        P.c.drawArc(rect, -90, sweep, False, sk.Paint(AntiAlias=True, Color=P.color(v.accent), Style=sk.Paint.kStroke_Style,
                                                      StrokeWidth=sw * snap, StrokeCap=sk.Paint.kRound_Cap))
        ang = math.radians(-90 + sweep)
        hx, hy = cx + math.cos(ang) * r, cy + math.sin(ang) * r
        glow_circle(P, hx, hy, sw * 0.6, cards.FG, 0.6 * (1 - prog(local, 1.8, 0.6)), g.u(10))
    val = nb(b.get("value", ""))
    f = next((v.fonts.get("display", z) for z in (170, 150, 130, 110, 96, 84, 72) if v.fonts.get("display", z).measureText(val) <= r * 1.35),
             v.fonts.get("display", 72))
    w = f.measureText(val)
    if count_parts(val):
        odometer(P, val, cx - w / 2, cy + f.getSize() * 0.36, f, cards.FG, e, ease_out(prog(local, 0.2, 0.4)))
    else:
        P.text(val, cx - w / 2, cy + f.getSize() * 0.36, f, cards.FG, e)
    if wide:
        h = _label_h(v, b.get("label", ""), text_w, 60, 5)
        _label_block(v, P, b.get("label", ""), text_x, cy - h / 2, text_w, local, 0.8, 60, max_lines=5)
    else:
        _label_block(v, P, b.get("label", ""), g.x0, cy + r + sw + g.u(50), g.cw, local, 0.8, 52, center=True)


def _person(P: Painter, x: float, y: float, s: float, rgb, a: float) -> None:
    P.c.drawCircle(x + s / 2, y + s * 0.22, s * 0.2, P.skia.Paint(AntiAlias=True, Color=P.color(rgb, a)))
    P.rrect(x + s * 0.18, y + s * 0.46, s * 0.64, s * 0.54, s * 0.22, rgb, a)


def icons(v, P: Painter, b: dict, local: float, t: float) -> None:
    """„X von Y“: Figuren fallen in einer Diagonalwelle ins Raster und federn, dann färbt eine Welle X Figuren ein
    (mit kurzem Aufleuchten); der Zähler oben rollt mit."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    from app.creator.storyboard import first_number

    x_val = first_number(b.get("value", "")) or 0.0
    total = float(b.get("total") or 1)
    unit = max(1, math.ceil(total / 100))
    n_all = math.ceil(total / unit)
    n_fill = round(x_val / unit)
    wide = _wide(g)
    hf = v.fonts.get("display", 120 if wide else 100)
    head = f"{fmt_num(x_val, 0, True)} von {fmt_num(total, 0, True)}"
    label = b.get("label", "") + (f" (1 Figur ≈ {fmt_num(unit, 0, True)})" if unit > 1 else "")
    if wide:
        side_w = g.cw * 0.4
        gx0, gw = g.x0 + side_w + g.u(60), g.cw - side_w - g.u(60)
        room_top, room_h = top, bottom - top
        lab_h = _label_h(v, label, side_w, 50, 5)
        hy = (top + bottom) / 2 - (hf.getSize() * 1.2 + lab_h) / 2 + hf.getSize()
        odometer(P, head, g.x0, hy, hf, v.accent, ease_out(prog(local, 0.1, 1.6)), ease_out(prog(local, 0.05, 0.3)))
        _label_block(v, P, label, g.x0, hy + g.u(40), side_w, local, 0.5, 50, max_lines=5)
    else:
        gx0, gw = g.x0, g.cw
        lab_h = _label_h(v, label, g.cw, 44, 2) + g.u(30)
        odometer(P, head, g.x0, top + hf.getSize(), hf, v.accent, ease_out(prog(local, 0.1, 1.6)), ease_out(prog(local, 0.05, 0.3)))
        room_top = top + hf.getSize() * 1.3
        room_h = bottom - room_top - lab_h
        _label_block(v, P, label, g.x0, bottom - lab_h + g.u(30), g.cw, local, 0.5, 44, max_lines=2)
    cols = 10 if n_all > 20 else min(n_all, 10)
    rows = math.ceil(n_all / cols)
    s = min(gw / cols, room_h / rows) * 0.84
    gap = s / 0.84 - s
    gx = gx0 + (gw - cols * (s + gap) + gap) / 2
    gy = room_top + (room_h - rows * (s + gap) + gap) / 2
    fill_t0, fill_dur = 1.0, 1.4
    for i in range(n_all):
        c, rr = i % cols, i // cols
        d = (c + rr) / max(1, cols + rows - 2)
        drop = spring(local - 0.15 - d * 0.6, 9, 6)
        if drop <= 0:
            continue
        x, y = gx + c * (s + gap), gy + rr * (s + gap) - g.u(160) * (1 - drop)
        filled_at = fill_t0 + fill_dur * (i / max(1, n_fill))
        filled = i < n_fill and local >= filled_at
        rgb = v.accent if filled else cards.LINE
        if filled:
            pop = bump(local - filled_at, 0.3)
            glow_circle(P, x + s / 2, y + s / 2, s * 0.55, v.accent, 0.5 * pop, s * 0.25)
            P.c.save()
            P.c.translate(x + s / 2, y + s / 2)
            P.c.scale(1 + 0.25 * pop, 1 + 0.25 * pop)
            _person(P, -s / 2, -s / 2, s, rgb, clamp(drop * 2))
            P.c.restore()
        else:
            _person(P, x, y, s, rgb, clamp(drop * 2))


def parliament(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Sitze fliegen von unten in den Halbkreis und färben sich je Gruppe ein; die Mehrheitslinie zeichnet sich, die
    Sitze bis zur Mehrheit bekommen einen Lichtkranz, fehlende Sitze der größten Gruppe pulsieren als Umriss.
    Querformat: Halbkreis links, Legende rechts."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items, pcol = party_items(b.get("items") or [])
    total = int(b.get("total") or sum(it["value"] for it in items))
    needed = int(b.get("needed") or 0)
    wide = _wide(g)
    lf = v.fonts.get("semi", 40)
    if wide:
        R = min(g.cw * 0.3, (bottom - top) * 0.85)
        cx, cy = g.x0 + R + g.u(20), top + (bottom - top) / 2 + R * 0.5
        leg_x, leg_w = cx + R + g.u(100), g.x1 - (cx + R + g.u(100))
        leg_y = cy - R * 0.85
    else:
        cols = 2
        leg_rows = math.ceil(len(items) / cols) + (1 if needed else 0)
        leg_h = leg_rows * g.u(64) + g.u(60)
        R = min(g.cw / 2, (bottom - top - leg_h) * 0.92)
        cx, cy = g.x0 + g.cw / 2, top + R + g.u(10)
    rows = max(2, min(12, round(math.sqrt(total / 6))))
    r_in = R * 0.38
    radii = [r_in + (R - r_in) * (i + 0.5) / rows for i in range(rows)]
    counts = [max(1, round(total * r / sum(radii))) for r in radii]
    counts[-1] += total - sum(counts)
    seats = []
    for r, n in zip(radii, counts, strict=True):
        for j in range(n):
            ang = math.pi * (1 - (j + 0.5) / n) if n > 1 else math.pi / 2
            seats.append((ang, cx + r * math.cos(ang), cy - r * math.sin(ang)))
    seats.sort(key=lambda s: -s[0])
    seat_r = min((R - r_in) / rows * 0.36, math.pi * R / max(1, counts[-1]) * 0.42)
    colors = []
    for n, it in enumerate(items):
        colors += [pcol[n] if pcol else _palette(v, n)] * int(it["value"])
    # fehlende Sitze der ersten Gruppe nur hervorheben, wenn die Reihenfolge nicht die Sitzordnung ist
    first = int(items[0]["value"]) if items and not pcol else 10 ** 6
    t_line = 0.35 + 1.3 + 0.2
    halo_e = ease_out(prog(local, t_line + 0.4, 0.8))
    for i, (ang, x, y) in enumerate(seats):
        p = prog(local, 0.3 + i * (1.3 / max(1, total)), 0.45)
        if p <= 0:
            continue
        e = ease_out(p)
        sx, sy = cx + (x - cx) * 0.15, cy + R * 0.6
        px, py = sx + (x - sx) * e, sy + (y - sy) * e - math.sin(math.pi * e) * R * 0.25
        rgb = colors[i] if i < len(colors) else cards.LINE
        if needed and i < needed and halo_e > 0:
            ring(P, px, py, seat_r * 1.45, cards.FG, 0.35 * halo_e, g.u(2))
        if needed and first <= i < needed and local > t_line + 0.6:
            ring(P, px, py, seat_r * (1.1 + 0.15 * math.sin(local * 6)), v.accent, 0.9, g.u(4))
        P.c.drawCircle(px, py, seat_r * (0.6 + 0.4 * e), sk.Paint(AntiAlias=True, Color=P.color(rgb, clamp(p * 3))))
        if pcol and parties.is_dark(rgb):
            ring(P, px, py, seat_r * (0.6 + 0.4 * e), (205, 205, 212), 0.6 * clamp(p * 3), max(1.0, g.u(2)))
    if needed:
        a = ease_out(prog(local, t_line, 0.5))
        ang = math.pi * (1 - needed / total)  # Linie dort, wo die Mehrheit erreicht ist
        x0, y0 = cx + (r_in - g.u(30)) * math.cos(ang), cy - (r_in - g.u(30)) * math.sin(ang)
        x1, y1 = cx + (R + g.u(40)) * math.cos(ang), cy - (R + g.u(40)) * math.sin(ang)
        P.c.drawLine(x0, y0, x0 + (x1 - x0) * a, y0 + (y1 - y0) * a, sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.9), StrokeWidth=g.u(5),
                                                                                PathEffect=sk.DashPathEffect.Make([g.u(16), g.u(10)], 0)))
    # Legende
    rowh = g.u(66 if wide else 64)
    if wide:
        positions = [(leg_x, leg_y + n * rowh) for n in range(len(items))]
        w_cell = leg_w
    else:
        ly = cy + g.u(50)
        w_cell = g.cw / 2
        positions = [(g.x0 + (n % 2) * w_cell, ly + (n // 2) * rowh) for n in range(len(items))]
    for n, it in enumerate(items):
        a = ease_out(prog(local, 0.5 + n * 0.12, 0.35))
        x, y = positions[n]
        x -= g.u(40) * (1 - a)
        dot = pcol[n] if pcol else _palette(v, n)
        P.c.drawCircle(x + g.u(14), y + g.u(22), g.u(14), sk.Paint(AntiAlias=True, Color=P.color(dot, a)))
        if parties.is_dark(dot):
            ring(P, x + g.u(14), y + g.u(22), g.u(14), (205, 205, 212), 0.7 * a, max(1.0, g.u(2)))
        lab = str(it["label"])
        num = fmt_num(float(it["value"]), 0, True)
        while lf.measureText(f"{lab}: {num}") > w_cell - g.u(50) and len(lab) > 3:
            lab = lab[:-2] + "…"
        P.text(f"{lab}: ", x + g.u(42), y + g.u(36), lf, cards.FG, a)
        odometer(P, num, x + g.u(42) + lf.measureText(f"{lab}: "), y + g.u(36), v.fonts.get("bold", 40), cards.FG,
                 ease_out(prog(local, 0.5 + n * 0.12, 1.0)), a)
    if needed:
        y = (leg_y + len(items) * rowh + g.u(40)) if wide else (cy + g.u(50) + math.ceil(len(items) / 2) * rowh + g.u(30))
        x = leg_x if wide else g.x0
        a = ease_out(prog(local, t_line + 0.2, 0.4))
        mf = v.fonts.get("bold", 46)
        P.rrect(x, y + mf.getSize() * 0.5, g.u(40), g.u(5), g.u(2), cards.FG, a)
        P.text(f"Mehrheit: {fmt_num(float(needed), 0, True)} von {fmt_num(float(total), 0, True)}", x + g.u(56), y + mf.getSize() * 0.85, mf, cards.FG, a)


# ---------------------------------------------------------------- Abläufe und Zeit
def _nodes_path(P: Painter, pts: list[tuple[float, float]]):
    return _poly(P, pts)


def steps(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Ablauf: Eine Leitung zeichnet sich von Station zu Station, Stationen springen federnd auf, ein Lichtpunkt
    wandert bis zum aktuellen Schritt, der pulsiert. Querformat waagerecht, sonst senkrecht."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:5]
    n = len(items)
    if not n:
        return
    active = (b.get("active") or 0) - 1
    wide = _wide(g)
    nf = v.fonts.get("bold", 44)
    rad = g.u(44)
    per = 0.42
    t0 = 0.25
    if wide:
        col = g.cw / n
        ny = top + (bottom - top) * 0.36
        nodes = [(g.x0 + col * (i + 0.5), ny) for i in range(n)]
    else:
        f_try = v.fonts.get("semi", 48)
        heights = [len(wrap(f_try, it.get("label", ""), g.cw - rad * 2 - g.u(60))[:3]) * f_try.getSize() * 1.22 for it in items]
        rowh = min((bottom - top) / n, max(heights) + g.u(90))
        y0 = top + (bottom - top - rowh * n) / 2 + rowh / 2
        nodes = [(g.x0 + rad, y0 + rowh * i) for i in range(n)]
    # Leitung
    e_line = clamp((local - t0) / (per * max(1, n - 1)))
    if n > 1:
        path = _nodes_path(P, nodes)
        P.c.drawPath(path, sk.Paint(AntiAlias=True, Color=P.color(cards.LINE), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(6),
                                    PathEffect=sk.TrimPathEffect.Make(0, max(0.001, e_line))))
        if active > 0:
            e_act = ease_in_out(prog(local, t0 + per * n + 0.1, 0.4 + 0.25 * active))
            frac = e_act * active / (n - 1)
            if frac > 0:
                P.c.drawPath(path, sk.Paint(AntiAlias=True, Color=P.color(v.accent), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(8),
                                            PathEffect=sk.TrimPathEffect.Make(0, max(0.001, frac))))
                pm = sk.PathMeasure(path, False)
                pos, _tan = pm.getPosTan(pm.getLength() * frac)
                if e_act < 1:
                    glow_circle(P, pos.x(), pos.y(), g.u(26), v.accent, 0.9, g.u(12))
    for i, it in enumerate(items):
        x, y = nodes[i]
        s = spring(local - t0 - i * per, 9, 6)
        if s <= 0:
            continue
        hot = i == active or (active < 0 and i == n - 1 and False)
        done = active >= 0 and i <= active
        if hot and local > t0 + per * n + 0.4:
            k = (local * 0.8) % 1
            ring(P, x, y, rad + g.u(50) * k, v.accent, 0.6 * (1 - k), g.u(4))
            glow_circle(P, x, y, rad * 1.3, v.accent, 0.35, g.u(20))
        P.c.save()
        P.c.translate(x, y)
        P.c.scale(max(0.01, s), max(0.01, s))
        P.c.drawCircle(0, 0, rad, sk.Paint(AntiAlias=True, Color=P.color(v.accent if done else PANEL)))
        P.c.drawCircle(0, 0, rad, sk.Paint(AntiAlias=True, Color=P.color(v.accent if done else cards.MUTED), Style=sk.Paint.kStroke_Style,
                                           StrokeWidth=g.u(4)))
        num = str(i + 1)
        P.text(num, -nf.measureText(num) / 2, nf.getSize() * 0.36, nf, cards.BG if done else cards.FG, 1)
        P.c.restore()
        a0 = t0 + i * per + 0.15
        if wide:
            w = g.cw / n - g.u(36)
            f, lines, lh = fit(v.fonts, "semi", it.get("label", ""), w, bottom - y - rad - g.u(60), (58, 52, 48, 44, 40, 36, 32))
            for pw in place(f, lines, x - w / 2, y + rad + g.u(56) + f.getSize() * 0.9, lh, w, center=True):
                rise(P, pw, f, cards.FG if hot or active < 0 else _mix(cards.FG, cards.MUTED, 0.4), prog(local, a0 + pw.i * 0.04, 0.4))
        else:
            w = g.cw - rad * 2 - g.u(60)
            f = v.fonts.get("semi", 48)
            lines = wrap(f, it.get("label", ""), w)[:3]
            lh = f.getSize() * 1.22
            ty = y - len(lines) * lh / 2 + f.getSize() * 0.85
            for pw in place(f, lines, x + rad + g.u(40), ty, lh):
                rise(P, pw, f, cards.FG if hot or active < 0 else _mix(cards.FG, cards.MUTED, 0.35), prog(local, a0 + pw.i * 0.04, 0.4))


def timeline(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Zeitachse: Die Achse wächst, ein Lichtpunkt fährt von Datum zu Datum, jede Station springt auf und ihr Text
    steigt auf. Bei vielen Einträgen fährt die Kamera mit. Querformat waagerecht, sonst senkrecht."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:6]
    n = len(items)
    if not n:
        return
    wide = _wide(g)
    df = v.fonts.get("display", 52)
    per = 0.55
    t0 = 0.3
    head = clamp((local - t0) / (per * max(1, n - 1)))  # 0 … 1 über alle Stationen
    if wide:
        col = g.cw / n
        ay = top + (bottom - top) * 0.4
        xs = [g.x0 + col * (i + 0.5) for i in range(n)]
        P.rrect(g.x0, ay - g.u(3), g.cw * ease_out(prog(local, 0.0, 0.6)), g.u(6), g.u(3), cards.LINE, 1)
        hx = xs[0] + (xs[-1] - xs[0]) * ease_in_out(head)
        P.rrect(xs[0], ay - g.u(4), hx - xs[0], g.u(8), g.u(4), v.accent, 1)
        glow_circle(P, hx, ay, g.u(22), v.accent, 0.8 * (1 - prog(local, t0 + per * n, 0.5)), g.u(12))
        for i, it in enumerate(items):
            s = spring(local - t0 - i * per, 9, 6)
            if s <= 0:
                continue
            x = xs[i]
            P.c.drawCircle(x, ay, g.u(18) * s, sk.Paint(AntiAlias=True, Color=P.color(v.accent)))
            P.c.drawCircle(x, ay, g.u(8) * s, sk.Paint(AntiAlias=True, Color=P.color(cards.BG)))
            lab = nb(it.get("label", ""))
            f2 = next((v.fonts.get("display", z) for z in (76, 68, 60, 52, 44, 40) if v.fonts.get("display", z).measureText(lab) <= col - g.u(20)),
                      v.fonts.get("display", 40))
            lw = f2.measureText(lab)
            a = ease_out(prog(local, t0 + i * per, 0.4))
            P.text(lab, x - lw / 2, ay - g.u(44) - g.u(30) * (1 - a), f2, v.accent, a)
            w = col - g.u(30)
            f, lines, lh = fit(v.fonts, "semi", it.get("text", ""), w, bottom - ay - g.u(60), (58, 54, 50, 46, 42, 38, 34, 30))
            for pw in place(f, lines, x - w / 2, ay + g.u(60) + f.getSize(), lh, w, center=True):
                rise(P, pw, f, cards.FG, prog(local, t0 + i * per + 0.12 + pw.i * 0.03, 0.4))
        return
    lx, tx = g.x0 + g.u(24), g.x0 + g.u(80)
    for dz, tz in ((72, 60), (64, 54), (58, 50), (52, 46), (48, 42)):
        df, tf = v.fonts.get("display", dz), v.fonts.get("semi", tz)
        blocks = []
        for it in items:
            lines = wrap(tf, it.get("text", ""), g.cw - g.u(80))[:3]
            blocks.append((it, lines, df.getSize() * 1.35 + len(lines) * tf.getSize() * 1.22))
        gap = g.u(60)
        total = sum(h for _i, _l, h in blocks) + gap * (n - 1)
        if total <= (bottom - top) * 0.8:
            break
    ys, y = [], 0.0
    for _it, _l, h in blocks:
        ys.append(y)
        y += h + gap
    # Kamera: passt nicht alles, fährt sie mit dem Lichtpunkt nach unten
    over = max(0.0, total - (bottom - top))
    cam = over * ease_in_out(head)
    base = top + max(0.0, (bottom - top - total) / 2) - cam
    P.c.save()
    P.c.clipRect(sk.Rect.MakeLTRB(0, top - g.u(20), g.w, bottom + g.u(20)))
    P.rrect(lx - g.u(3), base, g.u(6), total * ease_out(prog(local, 0.0, 0.6 + per * n)), g.u(3), cards.LINE, 1)
    hy = base + ys[0] + (ys[-1] - ys[0]) * ease_in_out(head) + df.getSize() * 0.6
    P.rrect(lx - g.u(4), base + df.getSize() * 0.6, g.u(8), hy - base - df.getSize() * 0.6, g.u(4), v.accent, 1)
    glow_circle(P, lx, hy, g.u(22), v.accent, 0.8 * (1 - prog(local, t0 + per * n, 0.5)), g.u(12))
    for i, (it, lines, _h) in enumerate(blocks):
        yy = base + ys[i]
        s = spring(local - t0 - i * per, 9, 6)
        if s <= 0:
            continue
        P.c.drawCircle(lx, yy + df.getSize() * 0.6, g.u(18) * s, sk.Paint(AntiAlias=True, Color=P.color(v.accent)))
        P.c.drawCircle(lx, yy + df.getSize() * 0.6, g.u(8) * s, sk.Paint(AntiAlias=True, Color=P.color(cards.BG)))
        a = ease_out(prog(local, t0 + i * per, 0.4))
        P.text(nb(it.get("label", "")), tx + g.u(30) * (1 - a), yy + df.getSize() * 0.95, df, v.accent, a)
        for pw in place(tf, lines, tx, yy + df.getSize() * 1.35 + tf.getSize(), tf.getSize() * 1.22):
            rise(P, pw, tf, cards.FG, prog(local, t0 + i * per + 0.12 + pw.i * 0.03, 0.4))
    P.c.restore()


# ---------------------------------------------------------------- Stimmen und Texte
def quote(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Zitat: riesiges Anführungszeichen schwebt im Hintergrund, Wörter steigen auf, ein Textmarker wischt über die
    markierte Stelle; der Urheber kommt mit Monogramm von links."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    key = ("quote", id(b))
    by_f = v.fonts.get("bold", 42)
    role_f = v.fonts.get("semi", 34)
    av = g.u(96)
    if key not in v._layout_cache:
        f, lines, lh = fit(v.fonts, "semi", b.get("text", ""), g.cw - g.u(40), (bottom - top - av - g.u(120)) * 0.95, (72, 66, 60, 54, 48, 44, 40, 36))
        block = len(lines) * lh + g.u(70) + av
        y0 = top + (bottom - top - block) / 2
        placed = place(f, lines, g.x0 + g.u(40), y0 + f.getSize(), lh)
        marks = _mark_ranges(placed, b.get("mark", ""))
        v._layout_cache[key] = (f, placed, y0 + len(lines) * lh, marks, lh)
    f, placed, end_y, marks, lh = v._layout_cache[key]
    qf = v.fonts.get("display", 520)
    qa = ease_out(prog(local, 0.0, 0.6))
    P.text("„", g.x0 - g.u(30) + g.u(20) * math.sin(local * 0.7), placed[0].y + qf.getSize() * 0.55 - g.u(40) * local / 4, qf, v.accent, 0.16 * qa)
    P.rrect(g.x0, placed[0].y - f.getSize(), g.u(8), (end_y - placed[0].y + f.getSize() * 0.4) * ease_out(prog(local, 0.1, 0.6)), g.u(4), v.accent, 1)
    t_words = 0.25 + len(placed) * 0.045
    for k, (x, y, w) in enumerate(marks):
        marker(P, x, y, w, f, prog(local, t_words + 0.2 + k * 0.35, 0.5), v.accent, 0.4)
    for pw in placed:
        rise(P, pw, f, cards.FG, prog(local, 0.25 + pw.i * 0.045, 0.4))
    by = b.get("by", "")
    a = ease_out(prog(local, t_words, 0.5))
    if by and a > 0:
        name, _, role = by.partition(",")
        x = g.x0 + g.u(40) - g.u(60) * (1 - a)
        y = end_y + g.u(70)
        P.c.drawCircle(x + av / 2, y + av / 2, av / 2, P.skia.Paint(AntiAlias=True, Color=P.color(PANEL, a)))
        ring(P, x + av / 2, y + av / 2, av / 2, v.accent, a, g.u(4))
        ini = initials(name)
        inf = v.fonts.get("bold", 40)
        P.text(ini, x + av / 2 - inf.measureText(ini) / 2, y + av / 2 + inf.getSize() * 0.36, inf, cards.FG, a)
        tx = x + av + g.u(28)
        tw = g.x1 - tx
        nm = name.strip()
        while by_f.measureText(nm) > tw and len(nm) > 4:
            nm = nm[:-2] + "…"
        P.text(nm, tx, y + av / 2 - (g.u(4) if role else -by_f.getSize() * 0.36), by_f, cards.FG, a)
        if role.strip():
            rl = wrap(role_f, role.strip(), tw)[:1]
            P.text(" ".join(rl[0]) if rl else "", tx, y + av / 2 + role_f.getSize() * 1.2, role_f, cards.MUTED, a)


def _mark_ranges(placed, mark: str) -> list[tuple[float, float, float]]:
    """Wörter der markierten Stelle → Markerbereiche je Zeile (x, Grundlinie, Breite)."""
    from app.creator.storyboard import _plain

    target = _plain(mark).split()
    if not target:
        return []
    words = [_plain(pw.word) for pw in placed]
    for i in range(len(words) - len(target) + 1):
        if words[i:i + len(target)] == target:
            out: list[tuple[float, float, float]] = []
            for pw in placed[i:i + len(target)]:
                if out and abs(out[-1][1] - pw.y) < 1:
                    x, y, _w = out[-1]
                    out[-1] = (x, y, pw.x + pw.w - x)
                else:
                    out.append((pw.x, pw.y, pw.w))
            return out
    return []


def highlight(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Markierte Textstelle: Ein Artikelausschnitt (Medium, Datum, Überschrift aus der Datenbank, Auszug wörtlich aus
    dem Material) gleitet als Papier ins Bild, die Kamera fährt heran und ein Textmarker streicht die Stelle an."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    srcs = v.r.get("sources") or {}
    ref = next((x for x in b.get("refs") or [] if x in srcs), None)
    if ref is None:
        return
    from app.creator.generate import _de

    src = srcs[ref]
    key = ("hl", id(b))
    pad = g.u(50)
    w = min(g.cw, g.u(1200))
    mf, hf = v.fonts.get("bold", 30), v.fonts.get("bold", 46)
    if key not in v._layout_cache:
        head = wrap(hf, src.get("title") or "", w - 2 * pad)[:2]
        head_h = mf.getSize() * 1.6 + len(head) * hf.getSize() * 1.2 + g.u(30)
        excerpt = "… " + b.get("text", "").strip() + " …"
        f, lines, lh = fit(v.fonts, "regular", excerpt, w - 2 * pad, (bottom - top) * 0.8 - head_h - 2 * pad, (54, 50, 46, 42, 38, 34, 30), 1.35)
        h = pad + head_h + len(lines) * lh + pad
        placed = place(f, lines, pad, pad + head_h + f.getSize(), lh)
        v._layout_cache[key] = (head, head_h, f, placed, h, _mark_ranges(placed, b.get("mark", "")))
    head, head_h, f, placed, h, marks = v._layout_cache[key]
    x0 = g.x0 + (g.cw - w) / 2
    y0 = top + (bottom - top - h) / 2
    e = ease_out(prog(local, 0.05, 0.7))
    cam = 1 + 0.06 * ease_in_out(prog(local, 0.8, 3.5))
    focus = (marks[0][1] - f.getSize() * 0.4) if marks else h / 2
    P.c.save()
    P.c.translate(x0 + w / 2, y0 + focus)
    P.c.scale(cam, cam)
    P.c.rotate(-1.2 + 3.5 * (1 - e))
    P.c.translate(-w / 2, -focus + g.h * 0.5 * (1 - e))
    P.c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(g.u(14), g.u(22), w, h), g.u(10), g.u(10)),
                  sk.Paint(AntiAlias=True, Color=P.color((0, 0, 0), 0.45 * e), MaskFilter=blur(P, g.u(18))))
    P.rrect(0, 0, w, h, g.u(10), PAPER, e)
    meta = (src.get("name") or "") + (f" · {_de(src['date'])}" if src.get("date") else "")
    P.text(meta.upper(), pad, pad + mf.getSize(), mf, (120, 120, 130), e)
    for k, ln in enumerate(head):
        P.text(" ".join(ln), pad, pad + mf.getSize() * 1.6 + hf.getSize() * (1 + 1.2 * k), hf, INK, e)
    P.rrect(pad, pad + head_h - g.u(14), w - 2 * pad, g.u(2), 0, (200, 196, 188), e)
    for k, (x, y, ww) in enumerate(marks):
        marker(P, x, y, ww, f, prog(local, 1.1 + k * 0.4, 0.55), (250, 214, 90), 0.85)
    for pw in placed:
        P.word(pw, f, INK, e * (1.0 if not marks else 0.92))
    P.c.restore()


def headlines(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Schlagzeilen-Einspieler: Ausschnitte (Medium, Datum, Überschrift aus der Datenbank) fallen nacheinander auf
    einen Stapel, der Stapel federt nach, ein Textmarker unterstreicht die oberste Schlagzeile; die Kamera fährt heran."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    srcs = v.r.get("sources") or {}
    refs = [x for x in b.get("refs") or [] if x in srcs][:4]
    if not refs:
        return
    from app.creator.generate import _de

    w = min(g.cw, g.u(1150))
    hf, mf = v.fonts.get("bold", 54), v.fonts.get("semi", 30)
    clips = []
    for x in refs:
        lines = wrap(hf, srcs[x].get("title") or "", w - g.u(90))[:3]
        h = g.u(44) + mf.getSize() * 1.5 + len(lines) * hf.getSize() * 1.2 + g.u(40)
        meta = srcs[x]["name"] + (f" · {_de(srcs[x]['date'])}" if srcs[x].get("date") else "")
        clips.append((meta, lines, h))
    n = len(clips)
    every = 0.55
    span = bottom - top
    max_h = max(h for _m, _l, h in clips)
    offs = min(g.u(70), (span - max_h) / max(1, n - 1)) if n > 1 else 0
    stack_h = max_h + offs * (n - 1)
    cam = 1 + 0.05 * ease_in_out(prog(local, 0.5, 4.0))
    cx, cy = g.x0 + g.cw / 2, top + span / 2
    P.c.save()
    P.c.translate(cx, cy)
    P.c.scale(cam, cam)
    P.c.translate(-cx, -cy)
    y_top = top + (span - stack_h) / 2
    for i, (meta, lines, h) in enumerate(clips):
        tl = local - 0.1 - i * every
        if tl <= 0:
            continue
        e = ease_out(clamp(tl / 0.45))
        side = -1 if i % 2 == 0 else 1
        later = sum(1 for j in range(i + 1, n) if local - 0.1 - j * every > 0)
        shake = sum(bump(local - 0.1 - j * every - 0.35, 0.3) for j in range(i + 1, n))
        rot = side * (1.5 + 0.8 * i) + side * 12 * (1 - e) + shake * side * -0.8
        sc = 1 + 0.35 * (1 - e)
        dim = 0.55 * min(1.0, later * 0.5)
        P.c.save()
        P.c.translate(cx + side * g.u(16) * i, y_top + offs * i + h / 2)
        P.c.rotate(rot)
        P.c.scale(sc, sc)
        P.c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(-w / 2 + g.u(10), -h / 2 + g.u(24), w, h), g.u(12), g.u(12)),
                      sk.Paint(AntiAlias=True, Color=P.color((0, 0, 0), 0.5 * e), MaskFilter=blur(P, g.u(12))))
        P.rrect(-w / 2, -h / 2, w, h, g.u(12), _mix(PAPER, (90, 92, 100), dim), clamp(e * 3))
        P.rrect(-w / 2, -h / 2, g.u(12), h, g.u(4), v.accent, clamp(e * 3))
        yy = -h / 2 + g.u(44) + mf.getSize()
        P.text(meta.upper(), -w / 2 + g.u(48), yy, mf, (110, 110, 120), clamp(e * 3))
        yy += mf.getSize() * 0.5
        top_card = later == 0
        for k, ln in enumerate(lines):
            txt = " ".join(ln)
            by = yy + hf.getSize() * 1.2 * (k + 1)
            if top_card:
                marker(P, -w / 2 + g.u(48), by, hf.measureText(txt), hf, prog(tl, 0.55 + k * 0.25, 0.4), (250, 214, 90), 0.7)
            P.text(txt, -w / 2 + g.u(48), by, hf, _mix(INK, (70, 72, 80), dim), clamp(e * 3))
        P.c.restore()
    P.c.restore()


def map_(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Karte mit Kameraflug: Start weit draußen (Kontinent bzw. Deutschland), Flug zur Region, ihr Umriss zeichnet sich
    und füllt sich mit Leuchten; Markierung pulsiert, Beschriftung mit Führungslinie. Weitere Regionen (items) werden
    nacheinander angeflogen und hervorgehoben."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    regions = [b.get("region", "")] + [it.get("label", "") for it in b.get("items") or [] if it.get("label")]
    notes = [b.get("label", "")] + [it.get("text", "") for it in b.get("items") or [] if it.get("label")]
    key = ("map", tuple(regions), g.key)
    wide = _wide(g)
    lab_h = 0 if wide else g.u(150)
    vx, vy, vw, vh = (g.x0, top, g.cw * 0.62, bottom - top) if wide else (g.x0, top, g.cw, bottom - top - lab_h)
    if key not in v._layout_cache:
        sh = geo.scene(regions)
        if sh is None:
            v._layout_cache[key] = None
        else:
            proj = geo.projector(sh["wide"], vx, vy, vw, vh)

            def path_of(polys):
                p = sk.Path()
                for rng in polys:
                    pts = [proj(x, y) for x, y in rng]
                    p.moveTo(*pts[0])
                    for q in pts[1:]:
                        p.lineTo(*q)
                    p.close()
                return p

            ctx = path_of([r for c in sh["context"] for r in c])
            targets = [path_of(tp) for tp in sh["targets"]]
            views = []
            for bx in sh["views"]:
                (ax, ay), (bx2, by2) = proj(bx[0], bx[3]), proj(bx[2], bx[1])
                views.append(sk.Rect.MakeLTRB(ax, ay, bx2, by2))
            v._layout_cache[key] = (ctx, targets, views, sh["names"])
    L = v._layout_cache[key]
    if L is None:
        return
    ctx, targets, views, names = L
    n = len(targets)
    per = 2.2
    seg = min(n - 1, int(max(0.0, local - 0.2) // per)) if n > 1 else 0
    # Kamera: Weitwinkel → Region 1 → Region 2 …
    full = sk.Rect.MakeXYWH(vx, vy, vw, vh)

    def cam_for(r):
        s = min(vw / max(1.0, r.width()), vh / max(1.0, r.height()))
        return s, r.centerX(), r.centerY()

    s0, x0, y0 = cam_for(full)
    if seg == 0:
        k = ease_in_out(prog(local, 0.15, 1.4))
        s1, x1, y1 = cam_for(views[0])
        s0 = 1.0
    else:
        k = ease_in_out(prog(local, 0.2 + per * seg, 1.1))
        s0, x0, y0 = cam_for(views[seg - 1])
        s1, x1, y1 = cam_for(views[seg])
    zs = math.exp(math.log(s0) + (math.log(s1) - math.log(s0)) * k)
    zs *= 1 + 0.03 * ease_in_out(prog(local, 1.5, 6.0))
    cxw, cyw = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
    P.c.save()
    P.c.clipRect(sk.Rect.MakeLTRB(0, vy - g.u(10), g.w, vy + vh + g.u(10)))
    P.c.translate(vx + vw / 2, vy + vh / 2)
    P.c.scale(zs, zs)
    P.c.translate(-cxw, -cyw)
    a0 = ease_out(prog(local, 0.0, 0.5))
    P.c.drawPath(ctx, sk.Paint(AntiAlias=True, Color=P.color((46, 50, 63), a0)))
    P.c.drawPath(ctx, sk.Paint(AntiAlias=True, Color=P.color((84, 88, 104), a0), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(2) / zs))
    for i, tp in enumerate(targets):
        t_i = 1.0 if i == 0 else 0.2 + per * i + 0.6
        rgb = _palette(v, i)
        fill = ease_out(prog(local, t_i + 0.6, 0.6))
        if fill > 0:
            P.c.drawPath(tp, sk.Paint(AntiAlias=True, Color=P.color(rgb, 0.5 * fill), MaskFilter=blur(P, g.u(16) / zs)))
            P.c.drawPath(tp, sk.Paint(AntiAlias=True, Color=P.color(rgb, 0.85 * fill)))
        draw = ease_in_out(prog(local, t_i, 1.0))
        if draw > 0:
            P.c.drawPath(tp, sk.Paint(AntiAlias=True, Color=P.color(_mix(rgb, cards.FG, 0.3)), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(5) / zs,
                                      PathEffect=sk.TrimPathEffect.Make(0, max(0.001, draw))))
    P.c.restore()
    # Markierung und Beschriftung der aktuellen Region (in Bildschirmkoordinaten)
    cur = seg
    bnd = targets[cur].computeTightBounds()
    mx = vx + vw / 2 + (bnd.centerX() - cxw) * zs
    my = vy + vh / 2 + (bnd.centerY() - cyw) * zs
    t_i = 1.0 if cur == 0 else 0.2 + per * cur + 0.6
    pin = spring(local - t_i - 0.4, 9, 6)
    if pin > 0:
        for k in range(2):
            ph = ((local - t_i) * 0.7 + k * 0.5) % 1.0
            ring(P, mx, my, g.u(20) + g.u(100) * ph, cards.FG, 0.5 * (1 - ph), g.u(4))
        P.c.drawCircle(mx, my, g.u(16) * pin, sk.Paint(AntiAlias=True, Color=P.color(cards.FG)))
        P.c.drawCircle(mx, my, g.u(7) * pin, sk.Paint(AntiAlias=True, Color=P.color(_palette(v, cur))))
    lf, sf = v.fonts.get("display", 64), v.fonts.get("semi", 40)
    a = ease_out(prog(local, t_i + 0.4, 0.5)) * (1 - prog(local, 0.2 + per * (cur + 1) - 0.2, 0.2) if cur < n - 1 else 1)
    if wide:  # Karte läuft unter der Beschriftung aus (weicher Verlauf statt harter Kante)
        sx = vx + vw - g.u(40)
        P.c.drawRect(sk.Rect.MakeLTRB(sx, vy - g.u(10), g.w, vy + vh + g.u(10)), sk.Paint(Shader=sk.GradientShader.MakeLinear(
            [sk.Point(sx, 0), sk.Point(sx + g.u(260), 0)], [P.color(cards.BG, 0), P.color(cards.BG, 0.82)])))
        lx, lw = vx + vw + g.u(90), g.x1 - (vx + vw + g.u(90))
        ly = (top + bottom) / 2 - g.u(20)
    else:
        lx, lw = g.x0, g.cw
        ly = bottom - lab_h + lf.getSize() + g.u(20)
    if a > 0:
        # Führungslinie von der Markierung zur Beschriftung
        if wide:
            P.c.drawLine(mx + g.u(24), my, mx + (lx - g.u(20) - mx) * a, my + (ly - lf.getSize() * 0.4 - my) * a,
                         sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.45 * a), StrokeWidth=g.u(2)))
        else:
            P.c.drawLine(mx, my + g.u(24), mx, ly - lf.getSize() - g.u(10), sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.35 * a), StrokeWidth=g.u(2)))
        lf2 = lf if lf.measureText(names[cur]) <= lw - g.u(30) else v.fonts.get("display", 44)
        P.rrect(lx, ly - lf2.getSize() * 0.8, g.u(8), lf2.getSize() * 0.85, g.u(4), _palette(v, cur), a)
        P.text(names[cur], lx + g.u(30) - g.u(30) * (1 - a), ly, lf2, cards.FG, a)
        note = notes[cur] if cur < len(notes) else ""
        if note:
            for k, ln in enumerate(wrap(sf, note, lw - g.u(30))[:3 if wide else 1]):
                P.text(" ".join(ln), lx + g.u(30), ly + sf.getSize() * (1.35 + 1.25 * k), sf, cards.MUTED, a)


def versus(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Gegenüberstellung: Bild teilt sich entlang einer schrägen Linie, beide Seiten schieben sich mit getönter Fläche
    herein, Text steigt auf; „vs.“ schlägt mit Strahlenkranz in die Mitte."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:2]
    if len(items) < 2:
        return
    wide = _wide(g) or g.w >= g.h
    lf = v.fonts.get("display", 58)
    split = ease_in_out(prog(local, 0.0, 0.6))
    if wide:
        mid = g.x0 + g.cw / 2
        slant = (bottom - top) * 0.12
        line_pts = ((mid + slant, top), (mid - slant, bottom))
        P.c.drawLine(line_pts[0][0], top + (bottom - top) * (1 - split) * 0, line_pts[0][0] + (line_pts[1][0] - line_pts[0][0]) * split,
                     top + (bottom - top) * split, sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.8), StrokeWidth=g.u(4)))
        pw_ = g.cw / 2 - slant - g.u(70)
        panes = [(g.x0, top, pw_, bottom - top), (g.x1 - pw_, top, pw_, bottom - top)]
    else:
        mid = top + (bottom - top) / 2
        slant = g.cw * 0.06
        P.c.drawLine(g.x0, mid + slant, g.x0 + g.cw * split, mid + slant - 2 * slant * split,
                     sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.8), StrokeWidth=g.u(4)))
        panes = [(g.x0, top, g.cw, (bottom - top) / 2 - g.u(80)), (g.x0, mid + g.u(80), g.cw, (bottom - top) / 2 - g.u(80))]
    for i, it in enumerate(items):
        x, y, w, h = panes[i]
        s = spring(local - 0.2 - i * 0.25, 7, 6)
        side = -1 if i == 0 else 1
        dx = side * g.w * 0.5 * (1 - s) if wide else 0
        dy = side * g.u(200) * (1 - s) if not wide else 0
        rgb = parties.readable(parties.color(it.get("label", ""))) if parties.color(it.get("label", "")) else _palette(v, i)
        P.c.save()
        P.c.translate(dx, dy)
        halo(P, x + w / 2, y + h / 2, max(w, h) * 0.7, rgb, 0.18 * clamp(s))
        lab = it.get("label", "")
        lf2 = lf if lf.measureText(lab) <= w else v.fonts.get("display", 44)
        key = ("vs", id(b), i)
        if key not in v._layout_cache:
            v._layout_cache[key] = fit(v.fonts, "semi", it.get("text", ""), w, h - g.u(30) - lf2.getSize() * 1.6, (64, 58, 54, 50, 46, 42, 38, 34))
        f, lines, lh = v._layout_cache[key]
        y += max(0.0, (h - (g.u(30) + lf2.getSize() * 1.6 + len(lines) * lh)) / 2) if wide else 0
        P.rrect(x, y, g.u(70) * clamp(s), g.u(8), g.u(4), rgb, 1)
        P.text(lab, x, y + g.u(30) + lf2.getSize(), lf2, rgb, clamp(s * 2))
        ty = y + g.u(30) + lf2.getSize() * 1.6
        P.c.restore()
        for pw in place(f, lines, x + dx, ty + f.getSize() + dy, lh):
            rise(P, pw, f, cards.FG, prog(local, 0.5 + i * 0.25 + pw.i * 0.035, 0.4))
    vs = spring(local - 0.75, 9, 5)
    if vs > 0:
        cx = g.x0 + g.cw / 2 if wide else g.x0 + g.cw / 2
        cy = (top + bottom) / 2
        r = g.u(62)
        burst(P, cx, cy, r * 1.1, r * 2.6, prog(local, 0.75, 0.6), v.accent, g.u(5), 12)
        glow_circle(P, cx, cy, r * 1.2, v.accent, 0.45, g.u(24))
        P.c.save()
        P.c.translate(cx, cy)
        P.c.scale(max(0.01, vs), max(0.01, vs))
        P.c.rotate(-8 * (1 - clamp(vs)))
        P.c.drawCircle(0, 0, r, sk.Paint(AntiAlias=True, Color=P.color(cards.FG)))
        vf = v.fonts.get("display", 44)
        P.text("vs.", -vf.measureText("vs.") / 2, vf.getSize() * 0.36, vf, cards.BG, 1)
        P.c.restore()


def bubbles(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Sicht der Medienlager: je Lager eine schwebende Blase mit Namen, darunter bzw. daneben seine Darstellung; die
    Blasen tauchen federnd auf und treiben leicht."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:4]
    n = len(items)
    if not n:
        return
    cols = 2 if (_wide(g) or n >= 3) and g.w >= g.h * 0.75 else 1
    if n == 2 and not _wide(g):
        cols = 1
    rows = math.ceil(n / cols)
    gap = g.u(36)
    cw = (g.cw - gap * (cols - 1)) / cols
    ch = min((bottom - top - gap * (rows - 1)) / rows, g.u(380))
    y0 = top + (bottom - top - rows * ch - gap * (rows - 1)) / 2
    bf = v.fonts.get("bold", 36)
    for i, it in enumerate(items):
        s = spring(local - 0.15 - i * 0.35, 8, 6)
        if s <= 0:
            continue
        x = g.x0 + (i % cols) * (cw + gap)
        y = y0 + (i // cols) * (ch + gap)
        fy = g.u(8) * math.sin(local * 1.4 + i * 1.7)
        rgb = _palette(v, i)
        br = min(ch * 0.32, g.u(110))
        bx, by = x + br, y + br + fy
        P.c.save()
        P.c.translate(bx, by)
        P.c.scale(max(0.01, s), max(0.01, s))
        halo(P, 0, 0, br * 1.6, rgb, 0.25)
        P.c.drawCircle(0, 0, br, sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeRadial(sk.Point(-br * 0.3, -br * 0.4), br * 1.4,
                                                                                            [P.color(_mix(rgb, cards.FG, 0.35)), P.color(rgb), P.color(_mix(rgb, cards.BG, 0.4))])))
        P.c.drawCircle(-br * 0.35, -br * 0.4, br * 0.18, sk.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.35)))
        lab = it.get("label", "")
        lines = wrap(bf, lab, br * 1.7)[:2]
        for k, ln in enumerate(lines):
            txt = " ".join(ln)
            P.text(txt, -bf.measureText(txt) / 2, (k - (len(lines) - 1) / 2) * bf.getSize() * 1.15 + bf.getSize() * 0.36, bf, cards.BG, 1)
        P.c.restore()
        tx = x + 2 * br + g.u(30)
        tw = x + cw - tx
        f, lines, lh = fit(v.fonts, "semi", it.get("text", ""), tw, ch, (46, 42, 38, 34, 30))
        ty = y + (ch - len(lines) * lh) / 2 + f.getSize() * 0.9 + fy * 0.5
        for pw in place(f, lines, tx, ty, lh):
            rise(P, pw, f, cards.FG, prog(local, 0.35 + i * 0.35 + pw.i * 0.03, 0.4))


def coverage(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Wer berichtet? Je Medien-Bubble ein Kreis, Fläche nach Zahl der Quellen (Daten aus Parallax); die Kreise wachsen
    federnd, Zahlen rollen, Bubbles ohne Bericht bleiben als gestrichelter Umriss."""
    sk = P.skia
    b2 = dict(b)
    b2.setdefault("title", "Wer berichtet? Quellen je Medienlager")
    g = v.g
    top, bottom = frame_area(v, P, b2, local)
    items = b.get("items") or []
    if not items:
        return
    n = len(items)
    cols = (n if n <= 5 else math.ceil(n / 2)) if _wide(g) else (n if n <= 3 else (2 if n == 4 else 3))
    rows = math.ceil(n / cols)
    cell_w = g.cw / cols
    words = [w for it in items for w in str(it.get("label", "")).split()]
    lf = next((v.fonts.get("semi", z) for z in (36, 32, 28, 25, 22) if max(v.fonts.get("semi", z).measureText(w) for w in words) <= cell_w - g.u(16)),
              v.fonts.get("semi", 22))
    cell_h = (bottom - top) / rows
    mx = max(float(it.get("value") or 0) for it in items) or 1
    r_max = min(cell_w * 0.42, (cell_h - lf.getSize() * 2.8) * 0.5)
    nf = v.fonts.get("display", 72)
    for i, it in enumerate(items):
        val = float(it.get("value") or 0)
        cx = g.x0 + cell_w * (i % cols + 0.5)
        cy = top + cell_h * (i // cols) + r_max + g.u(10)
        r = r_max * math.sqrt(val / mx) if val else r_max * 0.5
        s = spring(local - 0.2 - i * 0.15, 8, 6)
        if s <= 0:
            continue
        rgb = PALETTE[i % len(PALETTE)]
        if val:
            halo(P, cx, cy, r * 1.5 * s, rgb, 0.22)
            P.c.drawCircle(cx, cy, max(0.0, r * s), sk.Paint(AntiAlias=True, Color=P.color(rgb, 0.9)))
            num = fmt_num(val, 0, True)
            nf2 = nf if nf.measureText(num) < r * 1.5 else v.fonts.get("display", 44)
            if r * s > nf2.getSize() * 0.7:
                odometer(P, num, cx - nf2.measureText(num) / 2, cy + nf2.getSize() * 0.36, nf2, cards.BG, ease_out(prog(local, 0.2 + i * 0.15, 1.0)))
        else:
            P.c.drawCircle(cx, cy, r * s, sk.Paint(AntiAlias=True, Color=P.color(cards.MUTED, 0.8), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(3),
                                                   PathEffect=sk.DashPathEffect.Make([g.u(10), g.u(8)], local * g.u(10))))
        lab = str(it.get("label", ""))
        lines = wrap(lf, lab, cell_w - g.u(20))[:2]
        a = ease_out(prog(local, 0.4 + i * 0.15, 0.4))
        for k, ln in enumerate(lines):
            txt = " ".join(ln)
            P.text(txt, cx - lf.measureText(txt) / 2, cy + r_max + g.u(20) + lf.getSize() * (1 + 1.2 * k), lf, cards.FG, a)
        if not val:
            sh = "keine"
            P.text(sh, cx - lf.measureText(sh) / 2, cy + lf.getSize() * 0.36, lf, cards.MUTED, a)


def people(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Beteiligte: Karten mit Monogramm, Name und Rolle fliegen gestaffelt herein, Ringe um die Monogramme zeichnen
    sich; eine Karte nach der anderen leuchtet kurz auf."""
    sk = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:6]
    n = len(items)
    if not n:
        return
    photos = [it["image"] for it in items if it.get("image")]
    if photos:
        bottom -= credits_line(v, P, photos, ease_out(prog(local, 1.0, 0.5)), bottom)
    cols = min(n, 3) if _wide(g) else (2 if n >= 4 else 1)
    rows = math.ceil(n / cols)
    gap = g.u(36)
    cw = (g.cw - gap * (cols - 1)) / cols
    ch = min((bottom - top - gap * (rows - 1)) / rows, g.u(260 if cols == 1 else 400))
    y0 = top + (bottom - top - rows * ch - gap * (rows - 1)) / 2
    nf, rf, inf = v.fonts.get("bold", 46), v.fonts.get("semi", 36), v.fonts.get("display", 50)
    for i, it in enumerate(items):
        s = spring(local - 0.15 - i * 0.22, 7, 6)
        if s <= 0:
            continue
        x = g.x0 + (i % cols) * (cw + gap)
        y = y0 + (i // cols) * (ch + gap)
        dy = g.u(120) * (1 - s)
        pc = parties.in_text(it.get("text", ""))
        rgb = parties.readable(pc) if pc else _palette(v, i)
        flash = bump(local - 1.4 - i * 0.3, 0.5)
        P.rrect(x, y + dy, cw, ch, g.u(22), PANEL, clamp(s * 2))
        if flash:
            P.rrect(x, y + dy, cw, ch, g.u(22), rgb, 0.9 * flash, stroke=g.u(4))
        av = min(ch * 0.55, g.u(120)) if cols == 1 else min(ch * 0.42, cw * 0.4, g.u(130))
        if cols == 1:
            ax, ay = x + g.u(30) + av / 2, y + dy + ch / 2
            tx, ty, tw = x + g.u(60) + av, y + dy + ch / 2 - g.u(6), cw - av - g.u(90)
            center = False
        else:
            ax, ay = x + cw / 2, y + dy + g.u(30) + av / 2
            tx, ty, tw = x + g.u(20), y + dy + g.u(30) + av + g.u(30) + nf.getSize() * 0.9, cw - g.u(40)
            center = True
        has_photo = person_avatar(v, P, it.get("image"), ax, ay, av, clamp(s * 2), rgb)
        if not has_photo:
            P.c.drawCircle(ax, ay, av / 2, sk.Paint(AntiAlias=True, Shader=sk.GradientShader.MakeLinear(
                [sk.Point(ax, ay - av / 2), sk.Point(ax, ay + av / 2)], [P.color(_mix(rgb, cards.FG, 0.2)), P.color(_mix(rgb, cards.BG, 0.35))])))
        arc = ease_in_out(prog(local, 0.35 + i * 0.22, 0.8))
        if arc > 0:
            P.c.drawArc(sk.Rect.MakeLTRB(ax - av / 2 - g.u(8), ay - av / 2 - g.u(8), ax + av / 2 + g.u(8), ay + av / 2 + g.u(8)), -90, 360 * arc, False,
                        sk.Paint(AntiAlias=True, Color=P.color(rgb), Style=sk.Paint.kStroke_Style, StrokeWidth=g.u(4)))
        if not has_photo:
            ini = initials(it.get("label", ""))
            P.text(ini, ax - inf.measureText(ini) / 2, ay + inf.getSize() * 0.36, inf, cards.FG, clamp(s * 2))
        name = it.get("label", "")
        while nf.measureText(name) > tw and len(name) > 4:
            name = name[:-2] + "…"
        a = ease_out(prog(local, 0.3 + i * 0.22, 0.4))
        nx = tx + ((tw - nf.measureText(name)) / 2 if center else 0)
        P.text(name, nx, ty, nf, cards.FG, a)
        role = wrap(rf, it.get("text", ""), tw)[:2]
        for k, ln in enumerate(role):
            txt = " ".join(ln)
            rx = tx + ((tw - rf.measureText(txt)) / 2 if center else 0)
            P.text(txt, rx, ty + nf.getSize() * 0.5 + rf.getSize() * (1.2 + 1.2 * k), rf, rgb if k == 0 else cards.MUTED, a)

# ---------------------------------------------------------------- Fotos (creator/images.py)
_IMG_CACHE: dict = {}


def load_image(file: str | None, max_side: float):
    """Gespeichertes Foto als Skia-Bild, einmal auf die benötigte Größe verkleinert (spart Rechenzeit je Bild)."""
    import skia

    from app.creator.images import path_of

    if not file:
        return None
    key = (file, int(max_side))
    if key not in _IMG_CACHE:
        img = None
        p = path_of(file)
        if p.exists():
            img = skia.Image.open(str(p))
            k = max_side / max(img.width(), img.height())
            if k < 1:
                img = img.resize(max(1, int(img.width() * k)), max(1, int(img.height() * k)))
            img = img.makeRasterImage()
        if len(_IMG_CACHE) > 48:
            _IMG_CACHE.pop(next(iter(_IMG_CACHE)))
        _IMG_CACHE[key] = img
    return _IMG_CACHE[key]


def tone_filter(P: Painter, sat: float = 1.0, dark=None, light=None):
    """Farbfilter: Sättigung (0 = Graustufen) oder Duoton (Schatten → dark, Lichter → light)."""
    sk = P.skia
    lr, lg, lb = 0.2126, 0.7152, 0.0722
    if dark is not None and light is not None:
        rows = []
        for d, li in zip(dark, light, strict=True):
            k = (li - d) / 255
            rows += [k * lr, k * lg, k * lb, 0, d / 255]
        rows += [0, 0, 0, 1, 0]
        return sk.ColorFilters.Matrix(rows)
    s = sat
    m = [lr * (1 - s) + s, lg * (1 - s), lb * (1 - s), 0, 0,
         lr * (1 - s), lg * (1 - s) + s, lb * (1 - s), 0, 0,
         lr * (1 - s), lg * (1 - s), lb * (1 - s) + s, 0, 0,
         0, 0, 0, 1, 0]
    return sk.ColorFilters.Matrix(m)


def draw_cover(P: Painter, img, x: float, y: float, w: float, h: float, zoom: float = 1.0, fx: float = 0.5, fy: float = 0.4,
               dx: float = 0.0, dy: float = 0.0, cf=None, a: float = 1.0) -> None:
    """Bild füllt das Rechteck (Ausschnitt um den Fokuspunkt fx/fy), zoom > 1 = näher, dx/dy = Verschiebung in Bildanteilen."""
    sk = P.skia
    iw, ih = img.width(), img.height()
    k = max(w / iw, h / ih) * zoom
    sw, sh = w / k, h / k
    sx = clamp(iw * fx - sw / 2 + dx * iw, 0, max(0.0, iw - sw))
    sy = clamp(ih * fy - sh / 2 + dy * ih, 0, max(0.0, ih - sh))
    paint = sk.Paint(AntiAlias=True)
    if cf is not None:
        paint.setColorFilter(cf)
    if a < 1:
        paint.setAlphaf(clamp(a))
    P.c.drawImageRect(img, sk.Rect.MakeXYWH(sx, sy, sw, sh), sk.Rect.MakeXYWH(x, y, w, h), sk.SamplingOptions(sk.FilterMode.kLinear), paint)


def torn_rect(P: Painter, x: float, y: float, w: float, h: float, seed: int, amp: float):
    """Rechteck mit gerissenen Kanten (Papierschnipsel) – deterministisch je Bild."""
    import random

    rnd = random.Random(seed)
    path = P.skia.Path()
    pts = []
    step = max(6.0, amp * 1.6)

    def edge(x0, y0, x1, y1, nx, ny):
        n = max(2, int(math.hypot(x1 - x0, y1 - y0) / step))
        for k in range(n):
            f = k / n
            j = (rnd.random() - 0.5) * 2 * amp
            pts.append((x0 + (x1 - x0) * f + nx * j, y0 + (y1 - y0) * f + ny * j))

    edge(x, y, x + w, y, 0, 1)
    edge(x + w, y, x + w, y + h, 1, 0)
    edge(x + w, y + h, x, y + h, 0, 1)
    edge(x, y + h, x, y, 1, 0)
    path.moveTo(*pts[0])
    for q in pts[1:]:
        path.lineTo(*q)
    path.close()
    return path


def credit_text(v, P: Painter, img: dict, x: float, y: float, a: float, align: str = "right") -> None:
    """Bildnachweis klein am Bild (Pflicht bei CC BY/BY-SA): „Foto: … · Lizenz · Quelle“. x = rechter Rand, Mitte oder
    linker Rand (align); bleibt immer innerhalb der Inhaltsbreite, lange Urheber werden in der Mitte gekürzt."""
    from app.creator.images import credit

    f = v.fonts.get("regular", 22)
    s = credit(img)
    g = v.g
    while f.measureText(s) > g.cw and len(s) > 30:
        head, _, tail = s.partition(" · ")
        s = head[: max(14, len(head) - 6)].rstrip(" .…") + "… · " + tail
    w = f.measureText(s)
    xx = {"right": x - w, "center": x - w / 2}.get(align, x)
    xx = clamp(xx, g.x0, g.x1 - w)
    P.rrect(xx - v.g.u(10), y - f.getSize() * 1.05, w + v.g.u(20), f.getSize() * 1.45, v.g.u(6), (0, 0, 0), 0.45 * a)
    P.text(s, xx, y, f, (225, 225, 230), 0.92 * a)


def credits_line(v, P: Painter, imgs: list[dict], a: float, bottom: float) -> float:
    """Gemeinsamer Bildnachweis für mehrere Fotos (z. B. Personen), unten in der Inhaltsfläche (Unterkante bottom).
    Gleiche Urheber/Lizenzen werden zusammengefasst. → belegte Höhe."""
    if not imgs:
        return 0.0
    g = v.g
    f = v.fonts.get("regular", 22)
    parts = list(dict.fromkeys(f"{i.get('author') or 'unbekannt'} ({i.get('license') or i.get('provider', '')})" for i in imgs))
    lines = name_list(f, parts, g.cw, 2, prefix="Fotos: ", sep="; ")
    lh = f.getSize() * 1.35
    y0 = bottom - lh * (len(lines) - 1)
    for k, ln in enumerate(lines):
        P.text(ln, g.x0, y0 + k * lh, f, cards.MUTED, 0.9 * a)
    return lh * len(lines) + g.u(24)


def _seed(file: str) -> int:
    return sum(ord(c) * (i + 1) for i, c in enumerate(file or "x")) % 100_003


def photo(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Foto bildfüllend mit langsamer Kamerafahrt (Ken Burns), leicht entsättigt, dunkler Verlauf für die Lesbarkeit;
    Bildunterschrift als Etikett (steigt aus der Maske), Bildnachweis klein am Rand."""
    sk = P.skia
    g = v.g
    info = b.get("image") or {}
    img = load_image(info.get("file"), max(g.w, g.h) * 1.25)
    if img is None:
        return
    seed = _seed(info.get("file", ""))
    dur = max(2.5, float(b.get("_dur") or 6.0))
    e = ease_in_out(clamp(local / dur))
    zin = seed % 2 == 0
    zoom = (1.04 + 0.12 * e) if zin else (1.16 - 0.12 * e)
    dirx = 0.05 if seed % 3 else -0.05
    a = ease_out(prog(local, 0.0, 0.35))
    draw_cover(P, img, 0, 0, g.w, g.h, zoom, 0.5, 0.42, dirx * (e - 0.5), 0.0, tone_filter(P, 0.78), a)
    # Verläufe oben (Kopfzeile) und unten (Bildunterschrift, Untertitel)
    for y0, y1, a0, a1 in ((0, g.h * 0.22, 0.55, 0.0), (g.h * 0.45, g.h, 0.0, 0.78)):
        P.c.drawRect(sk.Rect.MakeLTRB(0, y0, g.w, y1), sk.Paint(Shader=sk.GradientShader.MakeLinear(
            [sk.Point(0, y0), sk.Point(0, y1)], [P.color((8, 9, 12), a0 * a), P.color((8, 9, 12), a1 * a)]), Dither=True))
    label = b.get("label") or ""
    if label:
        f = v.fonts.get("bold", 46)
        lines = wrap(f, label, g.cw * 0.9)[:2]
        lh = f.getSize() * 1.22
        y = g.cb - lh * (len(lines) - 1) - g.u(40)
        bar = ease_out(prog(local, 0.35, 0.4))
        P.rrect(g.x0, y - f.getSize() * 0.9, g.u(8), (lh * len(lines)) * bar, g.u(4), v.accent, 1)
        for pw in place(f, lines, g.x0 + g.u(26), y, lh):
            rise(P, pw, f, (250, 250, 250), prog(local, 0.45 + pw.i * 0.05, 0.45))
    credit_text(v, P, info, g.x1, g.cb + g.u(30), ease_out(prog(local, 0.6, 0.4)))


def _portrait_card(v, P: Painter, info: dict, cx: float, cy: float, w: float, h: float, local: float, t0: float, rot: float,
                   bw: bool = True) -> float:
    """Ausgeschnittenes Porträt auf Papier mit Reißkante, Schatten und Klebestreifen; fällt federnd ein. → Federwert."""
    sk = P.skia
    g = v.g
    img = load_image(info.get("file"), max(w, h) * 1.6)
    s = spring(local - t0, 8, 6.5)
    if s <= 0 or img is None:
        return s
    seed = _seed(info.get("file", ""))
    P.c.save()
    P.c.translate(cx, cy + g.u(90) * (1 - s))
    P.c.rotate(rot * (0.4 + 0.6 * s) + 6 * (1 - s))
    sc = 0.85 + 0.15 * s
    P.c.scale(sc, sc)
    pad = g.u(16)
    paper = torn_rect(P, -w / 2 - pad, -h / 2 - pad, w + 2 * pad, h + 2 * pad, seed, g.u(5))
    shadow = sk.Paint(AntiAlias=True, Color=P.color((0, 0, 0), 0.55 * clamp(s)), MaskFilter=blur(P, g.u(18)))
    P.c.save()
    P.c.translate(g.u(12), g.u(22))
    P.c.drawPath(paper, shadow)
    P.c.restore()
    P.c.drawPath(paper, sk.Paint(AntiAlias=True, Color=P.color(PAPER, clamp(s * 2))))
    inner = torn_rect(P, -w / 2, -h / 2, w, h, seed + 7, g.u(2.5))
    P.c.save()
    P.c.clipPath(inner, doAntiAlias=True)
    # Gesicht meist im oberen Drittel: Fokus etwas über der Mitte, langsames Heranfahren
    z = 1.02 + 0.06 * ease_in_out(clamp((local - t0) / 6))
    cf = tone_filter(P, dark=(22, 22, 26), light=(246, 244, 238)) if bw else tone_filter(P, 0.85)
    draw_cover(P, img, -w / 2, -h / 2, w, h, z, 0.5, 0.33, 0, 0, cf, clamp(s * 2))
    P.c.restore()
    # Klebestreifen oben, halbtransparent in Akzentfarbe
    tw, th = w * 0.38, g.u(44)
    P.c.save()
    P.c.translate(0, -h / 2 - pad + g.u(4))
    P.c.rotate(-4 + (seed % 7))
    P.rrect(-tw / 2, -th / 2, tw, th, g.u(3), _mix(v.accent, (255, 255, 255), 0.25), 0.72 * clamp(s * 2))
    P.c.restore()
    P.c.restore()
    return s


def _grid(v, P: Painter, a: float) -> None:
    """Feines Raster im Hintergrund (Collage-Tisch)."""
    g = v.g
    step = g.u(90)
    paint = P.skia.Paint(AntiAlias=True, Color=P.color((255, 255, 255), 0.045 * a), StrokeWidth=max(1.0, g.u(1.5)))
    x = (g.w / 2) % step
    while x < g.w:
        P.c.drawLine(x, 0, x, g.h, paint)
        x += step
    y = (g.h / 2) % step
    while y < g.h:
        P.c.drawLine(0, y, g.w, y, paint)
        y += step


def portrait(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Person: Porträt im Collage-Stil (Schwarz-Weiß, Reißkante, Klebestreifen), daneben bzw. darunter Name in großer
    Schrift mit Akzent-Unterstrich und Funktion; ohne Foto ein großes Monogramm. Bildnachweis am Bild."""
    g = v.g
    _grid(v, P, ease_out(prog(local, 0, 0.6)))
    top, bottom = frame_area(v, P, b, local)
    info = b.get("image") or {}
    name, role = b.get("label", ""), b.get("text", "")
    wide = _wide(g)
    nf = v.fonts.get("display", 86 if wide else 78)
    rf = v.fonts.get("semi", 44)
    if wide:
        ph = min(bottom - top - g.u(40), g.u(760))
        pw_ = ph * 0.78
        cx, cy = g.x0 + pw_ / 2 + g.u(40), top + (bottom - top) / 2
        tx, tw = g.x0 + pw_ + g.u(140), g.cw - pw_ - g.u(140)
        ty = cy - g.u(40)
    else:
        ph = min((bottom - top) * 0.62, g.u(900))
        pw_ = min(ph * 0.8, g.cw * 0.78)
        ph = pw_ / 0.8
        cx, cy = g.x0 + g.cw / 2, top + g.u(30) + ph / 2
        tx, tw = g.x0, g.cw
        ty = cy + ph / 2 + g.u(70) + nf.getSize() * 0.8
    if info.get("file"):
        s = _portrait_card(v, P, info, cx, cy, pw_, ph, local, 0.1, -2.5 if _seed(info["file"]) % 2 else 2.5)
        if s > 0:
            credit_text(v, P, info, cx, cy + ph / 2 + g.u(62), ease_out(prog(local, 0.8, 0.4)), align="center")
    else:
        s = spring(local - 0.1, 8, 6.5)
        r = min(pw_, ph) * 0.38
        P.c.drawCircle(cx, cy, r * clamp(s), P.skia.Paint(AntiAlias=True, Color=P.color(PANEL)))
        ring(P, cx, cy, r * clamp(s), v.accent, clamp(s), g.u(5))
        f = v.fonts.get("display", 140)
        ini = initials(name)
        P.text(ini, cx - f.measureText(ini) / 2, cy + f.getSize() * 0.36, f, cards.FG, clamp(s * 2))
    # Name (passt sich der Breite an, nie abgeschnitten), Unterstrich wächst, Funktion steigt auf
    f2, lines, lh = fit(v.fonts, "display", name, tw, nf.getSize() * 2.6, (86, 78, 70, 62, 54, 48) if wide else (78, 70, 62, 54, 48))
    placed = place(f2, lines, tx, ty if wide else ty, lh, tw, center=not wide)
    for pw in placed:
        rise(P, pw, f2, cards.FG, prog(local, 0.45 + pw.i * 0.06, 0.45))
    y_end = placed[-1].y if placed else ty
    u = ease_in_out(prog(local, 0.75, 0.5))
    ul_w = min(tw, g.u(260))
    ul_x = tx if wide else g.x0 + (g.cw - ul_w) / 2
    P.rrect(ul_x, y_end + g.u(26), ul_w * u, g.u(8), g.u(4), v.accent, 1)
    if role:
        _label_block(v, P, role, tx, y_end + g.u(60), tw, local, 0.85, 44, center=not wide, rgb=parties.readable(parties.in_text(role)) if parties.in_text(role) else _mix(cards.FG, v.accent, 0.35), max_lines=2)


def person_avatar(v, P: Painter, info: dict | None, ax: float, ay: float, d: float, a: float, rgb) -> bool:
    """Rundes Personenfoto (Graustufen) im Kreis; → False, wenn kein Foto da ist (dann zeichnet der Aufrufer Initialen)."""
    if not info or not info.get("file"):
        return False
    img = load_image(info["file"], d * 2)
    if img is None:
        return False
    sk = P.skia
    P.c.save()
    clip = sk.Path()
    clip.addCircle(ax, ay, d / 2)
    P.c.clipPath(clip, doAntiAlias=True)
    draw_cover(P, img, ax - d / 2, ay - d / 2, d, d, 1.15, 0.5, 0.3, 0, 0, tone_filter(P, 0.15), a)
    P.c.restore()
    return True



DRAW = {"kinetic": kinetic, "number": number, "compare": compare, "bars": bars, "line": line, "donut": donut, "icons": icons,
        "parliament": parliament, "steps": steps, "timeline": timeline, "quote": quote, "highlight": highlight, "headlines": headlines,
        "map": map_, "versus": versus, "bubbles": bubbles, "coverage": coverage, "people": people, "photo": photo, "portrait": portrait}
