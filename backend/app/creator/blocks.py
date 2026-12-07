"""Bausteine für den Storyboard-Modus des animierten Videos (creator/storyboard.py legt fest, welcher wann erscheint).

Jeder Baustein zeichnet sich in die Inhaltsfläche des Formats (Video.g: x0…x1, ct…cb) und animiert sich anhand seiner
lokalen Zeit selbst. Alle Werte kommen aus dem geprüften Storyboard bzw. der Datenbank; hier wird nur gezeichnet.
"""
from __future__ import annotations

import math

from app.creator import cards
from app.creator import geo
from app.creator.video import (Painter, clamp, count_parts, ease_back, ease_in_out, ease_out, fit, fmt_num, name_list, nb,
                               place, prog, wrap)

PALETTE = [(224, 162, 58), (92, 140, 214), (110, 186, 140), (206, 120, 168), (150, 150, 168), (214, 176, 96), (120, 200, 210), (190, 110, 90)]
PAPER, INK = (240, 236, 228), (28, 30, 36)


def _palette(v, n: int) -> tuple:
    return v.accent if n == 0 else PALETTE[n % len(PALETTE)]


def _shown(it: dict) -> str:
    if it.get("shown"):
        return nb(str(it["shown"]))
    val = float(it.get("value") or 0)
    return fmt_num(val, 0 if val.is_integer() else 1, True)


# ---------------------------------------------------------------- Rahmen: Überschrift und Quelle
def frame_area(v, P: Painter, b: dict, local: float) -> tuple[float, float]:
    """Überschrift oben, Quelle unten → (Oberkante, Unterkante) der freien Fläche."""
    g = v.g
    top, bottom = g.ct, g.cb
    if b.get("title"):
        f = v.fonts.get("bold", 40)
        lines = wrap(f, b["title"], g.cw - g.u(30))[:2]
        a = ease_out(prog(local, 0.05, 0.35))
        lh = f.getSize() * 1.2
        P.rrect(g.x0, top + g.u(4), g.u(8), lh * len(lines) - g.u(6), g.u(4), v.accent, a)
        for n, ln in enumerate(lines):
            P.text(" ".join(ln), g.x0 + g.u(28) - g.u(20) * (1 - a), top + f.getSize() * 0.95 + n * lh, f, cards.FG, a)
        top += lh * len(lines) + g.u(40)
    srcs = v.r.get("sources") or {}
    names = list(dict.fromkeys(srcs[x]["name"] for x in b.get("refs") or [] if x in srcs))
    if b.get("block") == "coverage":
        names = ["eigene Auswertung von Parallax"]
    if names and b.get("block") != "headlines":
        f = v.fonts.get("regular", 28)
        line = name_list(f, names, g.cw, 1, prefix="Quelle: ")[0]
        P.text(line, g.x0, bottom, f, cards.MUTED, 0.9 * ease_out(prog(local, 0.6, 0.4)))
        bottom -= g.u(50)
    return top, bottom


# ---------------------------------------------------------------- Bausteine
def kinetic(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Kernsatz groß: Wörter springen nacheinander ins Bild, Zahlen und das letzte Wort in Akzentfarbe."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    key = ("kin", id(b))
    if key not in v._layout_cache:
        f, lines, lh = fit(v.fonts, "display", b.get("text", ""), g.cw, (bottom - top) * 0.75, (128, 116, 104, 96, 88, 80, 72, 64, 56))
        y0 = top + (bottom - top - len(lines) * lh) / 2 + f.getSize() * 0.9
        v._layout_cache[key] = (f, place(f, lines, g.x0, y0, lh), lh)
    f, placed, lh = v._layout_cache[key]
    n = len(placed)
    for pw in placed:
        e = prog(local, 0.08 + pw.i * 0.09, 0.35)
        hot = pw.i == n - 1 or any(ch.isdigit() for ch in pw.word)
        P.word(pw, f, v.accent if hot else cards.FG, clamp(e * 2.5), dy=g.u(30) * (1 - ease_out(e)), scale=0.6 + 0.4 * ease_back(e))
    u = ease_in_out(prog(local, 0.1 + n * 0.09, 0.5))
    last = placed[-1]
    P.rrect(g.x0, last.y + lh * 0.3, g.cw * 0.3 * u, g.u(10), g.u(5), v.accent, 1)


def number(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Große Zahl zählt hoch, dahinter ein sich ausbreitender Ring; Bedeutung darunter."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    val = nb(b.get("value", ""))
    f = next((v.fonts.get("display", z) for z in (260, 230, 200, 170, 150, 130, 112, 96, 84) if v.fonts.get("display", z).measureText(val) <= g.cw),
             v.fonts.get("display", 84))
    lf = v.fonts.get("semi", 46)
    lab = wrap(lf, b.get("label", ""), g.cw)[:3]
    lh = lf.getSize() * 1.25
    block = f.getSize() * 1.05 + g.u(30) + len(lab) * lh
    y = top + (bottom - top - block) / 2 + f.getSize() * 0.85
    cx, cy = g.x0 + f.measureText(val) / 2, y - f.getSize() * 0.35
    ring = ease_out(prog(local, 0.2, 1.4))
    if ring < 1:
        r = g.cw * 0.6 * ring
        P.c.drawCircle(cx, cy, r, P.skia.Paint(AntiAlias=True, Color=P.color(v.accent, 0.22 * (1 - ring)), Style=P.skia.Paint.kStroke_Style,
                                                StrokeWidth=g.u(14)))
    cnt = count_parts(val)
    e = ease_out(prog(local, 0.1, 0.4))
    s = val
    if cnt:
        pre, x, dec, th, post = cnt
        s = pre + fmt_num(x * ease_out(prog(local, 0.15, 1.3)), dec, th) + post
    P.c.save()
    sc = 0.85 + 0.15 * ease_back(prog(local, 0.1, 0.5))
    P.c.translate(cx, cy)
    P.c.scale(sc, sc)
    P.text(s, -f.measureText(val) / 2, f.getSize() * 0.35, f, v.accent, e)
    P.c.restore()
    for n, ln in enumerate(lab):
        a = ease_out(prog(local, 0.6 + n * 0.1, 0.4))
        P.text(" ".join(ln), g.x0, y + g.u(30) + lf.getSize() + n * lh + g.u(16) * (1 - a), lf, cards.FG, a)


def bars(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Balkenvergleich: Balken wachsen gestaffelt, Werte erscheinen am Ende."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    lf, vf = v.fonts.get("semi", 38), v.fonts.get("bold", 38)
    above = max(lf.measureText(str(it.get("label", ""))) for it in items) + g.u(24) > g.cw * 0.34
    row = min(g.u(150 if above else 120), (bottom - top) / max(1, len(items)))
    bh = min(g.u(64), row * (0.42 if above else 0.6))
    y0 = top + (bottom - top - row * len(items)) / 2
    vals = [abs(float(it.get("value") or 0)) for it in items]
    mx = max(vals) or 1
    label_w = 0 if above else max(lf.measureText(str(it.get("label", ""))) for it in items) + g.u(24)
    track = g.cw - label_w
    for n, it in enumerate(items):
        y = y0 + n * row
        a = ease_out(prog(local, 0.2 + n * 0.15, 0.3))
        e = ease_out(prog(local, 0.3 + n * 0.15, 0.9))
        lab = str(it.get("label", ""))
        if above:
            P.text(lab, g.x0, y + lf.getSize(), lf, cards.FG, a)
            by = y + lf.getSize() * 1.45
        else:
            by = y + (row - bh) / 2
            P.text(lab, g.x0, by + bh / 2 + lf.getSize() * 0.36, lf, cards.FG, a)
        P.rrect(g.x0 + label_w, by, track, bh, g.u(12), cards.LINE, 0.5 * a)
        bw = max(g.u(14), track * vals[n] / mx) * e
        P.rrect(g.x0 + label_w, by, bw, bh, g.u(12), _palette(v, 0) if vals[n] == mx else v.accent, a)
        shown = _shown(it)
        sw = vf.measureText(shown)
        inside = bw - sw - g.u(24) > 0
        x = g.x0 + label_w + (bw - sw - g.u(16) if inside else bw + g.u(14))
        P.text(shown, x, by + bh / 2 + vf.getSize() * 0.36, vf, cards.BG if inside else cards.FG, prog(local, 0.8 + n * 0.15, 0.3))


def line(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Verlauf: Linie zeichnet sich von links nach rechts, Fläche darunter, Punkte mit Werten."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    vals = [float(it.get("value") or 0) for it in items]
    lo, hi = min(vals), max(vals)
    if lo > 0 and lo / (hi or 1) < 0.5:
        lo = 0.0
    else:
        lo -= (hi - lo) * 0.2 or abs(hi) * 0.1 or 1
    hi += (hi - lo) * 0.12 or 1
    xf = v.fonts.get("semi", 30)
    vf = v.fonts.get("bold", 34)
    x0, x1 = g.x0 + g.u(20), g.x1 - g.u(20)
    y0, y1 = top + g.u(70), bottom - g.u(60)
    pts = [(x0 + (x1 - x0) * i / max(1, len(items) - 1), y1 - (y1 - y0) * (val - lo) / (hi - lo)) for i, val in enumerate(vals)]
    for k in range(4):  # Hilfslinien
        yy = y1 - (y1 - y0) * k / 3
        P.rrect(x0, yy, (x1 - x0) * ease_out(prog(local, 0.05 * k, 0.5)), g.u(2), 0, cards.LINE, 0.6)
    e = ease_in_out(prog(local, 0.3, 1.8))
    upto = e * (len(pts) - 1)
    k = int(upto)
    frac = upto - k
    path = skia.Path()
    path.moveTo(*pts[0])
    for i in range(1, k + 1):
        path.lineTo(*pts[i])
    cur = pts[k] if k + 1 >= len(pts) else (pts[k][0] + (pts[k + 1][0] - pts[k][0]) * frac, pts[k][1] + (pts[k + 1][1] - pts[k][1]) * frac)
    path.lineTo(*cur)
    area = skia.Path(path)
    area.lineTo(cur[0], y1)
    area.lineTo(pts[0][0], y1)
    area.close()
    P.c.drawPath(area, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
        [skia.Point(0, y0), skia.Point(0, y1)], [P.color(v.accent, 0.35), P.color(v.accent, 0.0)])))
    P.c.drawPath(path, skia.Paint(AntiAlias=True, Color=P.color(v.accent), Style=skia.Paint.kStroke_Style, StrokeWidth=g.u(8),
                                  StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))
    show_all = len(items) <= 5
    for i, (px, py) in enumerate(pts):
        reached = clamp((upto - i) * 3 + 1) if i <= upto + 0.001 else 0
        if reached <= 0:
            continue
        r = g.u(12) * ease_back(reached)
        P.c.drawCircle(px, py, r, skia.Paint(AntiAlias=True, Color=P.color(cards.BG)))
        P.c.drawCircle(px, py, r, skia.Paint(AntiAlias=True, Color=P.color(v.accent), Style=skia.Paint.kStroke_Style, StrokeWidth=g.u(5)))
        if show_all or i in (0, len(pts) - 1) or vals[i] == max(vals):
            s = _shown(items[i])
            w = vf.measureText(s)
            P.text(s, min(max(px - w / 2, g.x0), g.x1 - w), py - g.u(26), vf, cards.FG, reached)
        if len(items) <= 6 or i % 2 == 0 or i == len(items) - 1:
            lab = str(items[i].get("label", ""))
            w = xf.measureText(lab)
            P.text(lab, min(max(px - w / 2, g.x0), g.x1 - w), y1 + g.u(44), xf, cards.MUTED, ease_out(prog(local, 0.2, 0.4)))


def donut(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Anteil als Ring, der sich füllt; Prozentzahl zählt in der Mitte mit."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    from app.creator.storyboard import first_number

    pct = first_number(b.get("value", "")) or 0.0
    lf = v.fonts.get("semi", 44)
    lab = wrap(lf, b.get("label", ""), g.cw)[:3]
    lab_h = len(lab) * lf.getSize() * 1.25 + g.u(40)
    r = min(g.cw, bottom - top - lab_h) * 0.4
    cx, cy = g.x0 + g.cw / 2, top + (bottom - top - lab_h) / 2
    sw = r * 0.24
    rect = skia.Rect.MakeLTRB(cx - r, cy - r, cx + r, cy + r)
    P.c.drawArc(rect, 0, 360, False, skia.Paint(AntiAlias=True, Color=P.color(cards.LINE, 0.6), Style=skia.Paint.kStroke_Style, StrokeWidth=sw))
    e = ease_in_out(prog(local, 0.3, 1.4))
    P.c.drawArc(rect, -90, 360 * pct / 100 * e, False, skia.Paint(AntiAlias=True, Color=P.color(v.accent), Style=skia.Paint.kStroke_Style,
                                                                  StrokeWidth=sw, StrokeCap=skia.Paint.kRound_Cap))
    cnt = count_parts(nb(b.get("value", "")))
    s = nb(b.get("value", ""))
    if cnt:
        pre, x, dec, th, post = cnt
        s = pre + fmt_num(x * e, dec, th) + post
    f = next((v.fonts.get("display", z) for z in (150, 130, 110, 96, 84, 72) if v.fonts.get("display", z).measureText(nb(b.get("value", ""))) <= r * 1.4),
             v.fonts.get("display", 72))
    w = f.measureText(s)
    P.text(s, cx - w / 2, cy + f.getSize() * 0.35, f, cards.FG, ease_out(prog(local, 0.2, 0.4)))
    for n, ln in enumerate(lab):
        txt = " ".join(ln)
        P.text(txt, cx - lf.measureText(txt) / 2, cy + r + sw / 2 + g.u(40) + lf.getSize() + n * lf.getSize() * 1.25, lf, cards.FG,
               ease_out(prog(local, 0.8 + n * 0.1, 0.4)))


def _person(P: Painter, x: float, y: float, s: float, rgb, a: float) -> None:
    P.c.drawCircle(x + s / 2, y + s * 0.22, s * 0.2, P.skia.Paint(AntiAlias=True, Color=P.color(rgb, a)))
    P.rrect(x + s * 0.18, y + s * 0.46, s * 0.64, s * 0.54, s * 0.22, rgb, a)


def icons(v, P: Painter, b: dict, local: float, t: float) -> None:
    """„X von Y“: Symbolraster, X Symbole färben sich nacheinander ein."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    from app.creator.storyboard import first_number

    x_val = first_number(b.get("value", "")) or 0.0
    total = float(b.get("total") or 1)
    unit = max(1, math.ceil(total / 100))
    n_all = math.ceil(total / unit)
    n_fill = round(x_val / unit)
    hf = v.fonts.get("display", 90)
    head = f"{fmt_num(x_val, 0, True)} von {fmt_num(total, 0, True)}"
    lf = v.fonts.get("semi", 40)
    lab = wrap(lf, b.get("label", "") + (f" (1 Symbol ≈ {unit})" if unit > 1 else ""), g.cw)[:2]
    head_h = hf.getSize() * 1.2
    lab_h = len(lab) * lf.getSize() * 1.25 + g.u(20)
    room_h = bottom - top - head_h - lab_h - g.u(40)
    cols = 10 if n_all > 20 else min(n_all, 10)
    rows = math.ceil(n_all / cols)
    s = min(g.cw / cols, room_h / rows) * 0.86
    gap = s / 0.86 - s
    gx = g.x0 + (g.cw - cols * (s + gap) + gap) / 2
    P.text(head, g.x0, top + hf.getSize(), hf, v.accent, ease_out(prog(local, 0.05, 0.4)))
    gy = top + head_h + g.u(20)
    for i in range(n_all):
        cx, cy = gx + (i % cols) * (s + gap), gy + (i // cols) * (s + gap)
        appear = ease_out(prog(local, 0.2 + i * 0.008, 0.3))
        filled = i < n_fill and local > 0.6 + i * (1.4 / max(1, n_fill))
        _person(P, cx, cy, s, v.accent if filled else cards.LINE, appear)
    ly = gy + rows * (s + gap) + g.u(30)
    for n, ln in enumerate(lab):
        P.text(" ".join(ln), g.x0, ly + lf.getSize() + n * lf.getSize() * 1.25, lf, cards.FG, ease_out(prog(local, 0.5, 0.4)))


def parliament(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Sitze im Halbkreis, Gruppen von links nach rechts eingefärbt; Mehrheitslinie und Legende."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    total = int(b.get("total") or sum(it["value"] for it in items))
    lf = v.fonts.get("semi", 34)
    leg_rows = math.ceil(len(items) / (2 if g.w < g.h else 3)) + (1 if b.get("needed") else 0)
    leg_h = leg_rows * g.u(56) + g.u(20)
    R = min(g.cw / 2, (bottom - top - leg_h) * 0.92)
    cx, cy = g.x0 + g.cw / 2, top + R + g.u(10)
    rows = max(2, min(12, round(math.sqrt(total / 6))))
    r_in = R * 0.38
    radii = [r_in + (R - r_in) * (i + 0.5) / rows for i in range(rows)]
    per = [r for r in radii]
    s_tot = sum(per)
    counts = [max(1, round(total * r / s_tot)) for r in per]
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
        colors += [_palette(v, n)] * int(it["value"])
    for i, (_a, x, y) in enumerate(seats):
        appear = ease_back(prog(local, 0.2 + i * (1.2 / max(1, total)), 0.25))
        if appear <= 0:
            continue
        rgb = colors[i] if i < len(colors) else cards.LINE
        P.c.drawCircle(x, y, seat_r * max(0.0, appear), skia.Paint(AntiAlias=True, Color=P.color(rgb)))
    if b.get("needed"):
        a = ease_out(prog(local, 1.5, 0.4))
        P.c.drawLine(cx, cy - R - g.u(20), cx, cy - r_in + g.u(10), skia.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.8 * a), StrokeWidth=g.u(4),
                                                                              PathEffect=skia.DashPathEffect.Make([g.u(14), g.u(10)], 0)))
    ly = cy + g.u(40)
    cols = 2 if g.w < g.h else 3
    cw = g.cw / cols
    for n, it in enumerate(items):
        a = ease_out(prog(local, 0.4 + n * 0.12, 0.3))
        x, y = g.x0 + (n % cols) * cw, ly + (n // cols) * g.u(56)
        P.c.drawCircle(x + g.u(12), y + g.u(20), g.u(12), skia.Paint(AntiAlias=True, Color=P.color(_palette(v, n), a)))
        txt = f"{it['label']}: {fmt_num(float(it['value']), 0, True)}"
        while lf.measureText(txt) > cw - g.u(44) and len(txt) > 4:
            txt = txt[:-2]
        P.text(txt, x + g.u(36), y + g.u(32), lf, cards.FG, a)
    if b.get("needed"):
        y = ly + math.ceil(len(items) / cols) * g.u(56)
        P.text(f"Mehrheit: {fmt_num(float(b['needed']), 0, True)} von {fmt_num(float(total), 0, True)}", g.x0, y + g.u(32), v.fonts.get("bold", 36),
               cards.FG, ease_out(prog(local, 1.5, 0.4)))


def steps(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Ablauf: Kästen erscheinen nacheinander, verbunden durch Pfeile; der aktuelle Schritt leuchtet."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    n = len(items)
    active = (b.get("active") or 0) - 1
    horizontal = g.w > g.h
    f = v.fonts.get("semi", 40 if not horizontal else 46)
    nf = v.fonts.get("bold", 34)
    gap = g.u(60)
    if horizontal:
        bw, bh = (g.cw - gap * (n - 1)) / n, min(g.u(340), bottom - top)
    else:
        bw, bh = g.cw, min(g.u(170), (bottom - top - gap * (n - 1)) / n)
    total_h = bh if horizontal else n * bh + (n - 1) * gap
    y0 = top + (bottom - top - total_h) / 2
    for i, it in enumerate(items):
        a = ease_out(prog(local, 0.2 + i * 0.4, 0.4))
        x = g.x0 + (i * (bw + gap) if horizontal else 0)
        y = y0 + (0 if horizontal else i * (bh + gap))
        dx = (1 - a) * (g.u(-40) if horizontal else 0)
        dy = (1 - a) * (0 if horizontal else g.u(30))
        hot = i == active
        pulse = 0.5 + 0.5 * math.sin(local * 4) if hot else 0
        if hot:
            P.rrect(x - g.u(8) + dx, y - g.u(8) + dy, bw + g.u(16), bh + g.u(16), g.u(26), v.accent, 0.15 * a * (0.6 + 0.4 * pulse))
        P.rrect(x + dx, y + dy, bw, bh, g.u(20), (40, 43, 52), a)
        P.rrect(x + dx, y + dy, bw, bh, g.u(20), v.accent if hot else cards.LINE, a, stroke=g.u(4))
        r = g.u(28)
        P.c.drawCircle(x + dx + g.u(24) + r, y + dy + bh / 2 if not horizontal else y + dy + g.u(24) + r, r,
                       skia.Paint(AntiAlias=True, Color=P.color(v.accent if hot else cards.MUTED, a)))
        num = str(i + 1)
        ncx = x + dx + g.u(24) + r
        ncy = (y + dy + bh / 2) if not horizontal else (y + dy + g.u(24) + r)
        P.text(num, ncx - nf.measureText(num) / 2, ncy + nf.getSize() * 0.36, nf, cards.BG, a)
        tx = x + dx + (g.u(24) + 2 * r + g.u(24) if not horizontal else g.u(24))
        tw = bw - (tx - x - dx) - g.u(20)
        lines = wrap(f, it.get("label", ""), tw)[:3]
        lh = f.getSize() * 1.2
        ty = (y + dy + (bh - len(lines) * lh) / 2 + f.getSize() * 0.9) if not horizontal else (y + dy + g.u(24) + 2 * r + g.u(30) + f.getSize())
        for k, ln in enumerate(lines):
            P.text(" ".join(ln), tx, ty + k * lh, f, cards.FG, a)
        if i < n - 1:  # Pfeil zum nächsten Schritt
            pa = ease_out(prog(local, 0.4 + i * 0.4, 0.3))
            if horizontal:
                ax, ay = x + bw + g.u(10), y + bh / 2
                P.rrect(ax, ay - g.u(3), (gap - g.u(20)) * pa, g.u(6), g.u(3), cards.MUTED, pa)
            else:
                ax, ay = x + g.u(24) + r, y + bh + g.u(8)
                P.rrect(ax - g.u(3), ay, g.u(6), (gap - g.u(16)) * pa, g.u(3), cards.MUTED, pa)


def timeline(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Zeitachse: Linie wächst nach unten, Einträge mit Datum erscheinen nacheinander."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = b.get("items") or []
    df, tf = v.fonts.get("bold", 36), v.fonts.get("semi", 40)
    lx = g.x0 + g.u(20)
    tx = g.x0 + g.u(70)
    blocks = []
    for it in items:
        lines = wrap(tf, it.get("text", ""), g.cw - g.u(70))[:3]
        blocks.append((it, lines, df.getSize() * 1.3 + len(lines) * tf.getSize() * 1.22))
    gap = g.u(36)
    total = sum(h for _i, _l, h in blocks) + gap * (len(blocks) - 1)
    scale = min(1.0, (bottom - top) / total) if total else 1
    y = top + max(0.0, (bottom - top - total) / 2)
    e = ease_in_out(prog(local, 0.1, 0.4 + 0.45 * len(items)))
    P.rrect(lx - g.u(3), y, g.u(6), total * scale * e, g.u(3), cards.LINE, 1)
    for i, (it, lines, h) in enumerate(blocks):
        a = ease_out(prog(local, 0.3 + i * 0.45, 0.4))
        P.c.drawCircle(lx, y + df.getSize() * 0.6, g.u(14) * ease_back(prog(local, 0.3 + i * 0.45, 0.3)),
                       skia.Paint(AntiAlias=True, Color=P.color(v.accent)))
        P.text(nb(it.get("label", "")), tx + g.u(20) * (1 - a), y + df.getSize(), df, v.accent, a)
        for k, ln in enumerate(lines):
            P.text(" ".join(ln), tx + g.u(20) * (1 - a), y + df.getSize() * 1.3 + tf.getSize() + k * tf.getSize() * 1.22, tf, cards.FG, a)
        y += (h + gap) * scale


def quote(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Zitat mit großem Anführungszeichen, Wörter blenden nacheinander ein, Urheber darunter."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    key = ("quote", id(b))
    by_f = v.fonts.get("semi", 38)
    if key not in v._layout_cache:
        f, lines, lh = fit(v.fonts, "semi", b.get("text", ""), g.cw - g.u(40), (bottom - top) * 0.62, (64, 58, 52, 48, 44, 40, 36))
        block = len(lines) * lh + g.u(120) + by_f.getSize() * 2.6
        y0 = top + (bottom - top - block) / 2 + g.u(120)
        v._layout_cache[key] = (f, place(f, lines, g.x0 + g.u(40), y0 + f.getSize(), lh), y0 + len(lines) * lh)
    f, placed, end_y = v._layout_cache[key]
    qf = v.fonts.get("display", 260)
    qa = ease_back(prog(local, 0.05, 0.5))
    P.c.save()
    P.c.translate(g.x0, placed[0].y - f.getSize() - g.u(10))
    P.c.scale(max(0.01, qa), max(0.01, qa))
    P.text("„", 0, 0, qf, v.accent, 0.5 * clamp(qa))
    P.c.restore()
    P.rrect(g.x0, placed[0].y - f.getSize(), g.u(8), end_y - placed[0].y + f.getSize() * 0.4, g.u(4), v.accent,
            ease_out(prog(local, 0.2, 0.4)))
    for pw in placed:
        e = ease_out(prog(local, 0.25 + pw.i * 0.05, 0.35))
        P.word(pw, f, cards.FG, e, dy=g.u(14) * (1 - e))
    a = ease_out(prog(local, 0.4 + len(placed) * 0.05, 0.5))
    for n, ln in enumerate(wrap(by_f, "– " + b.get("by", ""), g.cw - g.u(40))[:2]):
        P.text(" ".join(ln), g.x0 + g.u(40) - g.u(30) * (1 - a), end_y + g.u(50) + by_f.getSize() + n * by_f.getSize() * 1.25, by_f, cards.MUTED, a)


def headlines(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Schlagzeilen-Einspieler: Ausschnitte mit Medium, Datum und Überschrift (aus der Datenbank) fliegen ins Bild."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    srcs = v.r.get("sources") or {}
    refs = [x for x in b.get("refs") or [] if x in srcs][:4]
    from app.creator.generate import _de

    hf, mf = v.fonts.get("bold", 46), v.fonts.get("semi", 28)
    cards_ = []
    for x in refs:
        lines = wrap(hf, srcs[x].get("title") or "", g.cw - g.u(80))[:3]
        h = g.u(40) + mf.getSize() * 1.4 + len(lines) * hf.getSize() * 1.2 + g.u(36)
        meta = srcs[x]["name"] + (f" · {_de(srcs[x]['date'])}" if srcs[x].get("date") else "")
        cards_.append((meta, lines, h))
    total = sum(h for _m, _l, h in cards_)
    gap = g.u(36)
    avail = bottom - top
    step_extra = gap if total + gap * (len(cards_) - 1) <= avail else (avail - total) / max(1, len(cards_) - 1)
    y = top + max(0.0, (avail - total - step_extra * (len(cards_) - 1)) / 2)
    for i, (meta, lines, h) in enumerate(cards_):
        e = ease_out(prog(local, 0.15 + i * 0.45, 0.55))
        side = -1 if i % 2 == 0 else 1
        rot = side * (1.6 + 4 * (1 - e))
        P.c.save()
        P.c.translate(g.x0 + g.cw / 2 + side * g.w * 0.7 * (1 - e), y + h / 2)
        P.c.rotate(rot)
        P.rrect(-g.cw / 2 + g.u(10), -h / 2 + g.u(14), g.cw, h, g.u(12), (0, 0, 0), 0.35 * e)  # Schatten
        P.rrect(-g.cw / 2, -h / 2, g.cw, h, g.u(12), PAPER, e)
        P.rrect(-g.cw / 2, -h / 2, g.u(10), h, g.u(4), v.accent, e)
        yy = -h / 2 + g.u(40) + mf.getSize()
        P.text(meta.upper(), -g.cw / 2 + g.u(40), yy, mf, (110, 110, 120), e)
        yy += mf.getSize() * 0.4
        for k, ln in enumerate(lines):
            P.text(" ".join(ln), -g.cw / 2 + g.u(40), yy + hf.getSize() * 1.2 * (k + 1), hf, INK, e)
        P.c.restore()
        y += h + step_extra


def map_(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Karte: Umgebung dezent, Zielregion zeichnet sich ein und füllt sich, Markierung pulsiert; langsamer Zoom."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    key = ("map", b.get("region"))
    lf = v.fonts.get("bold", 48)
    sf = v.fonts.get("semi", 36)
    if key not in v._layout_cache:
        sh = geo.shape(b.get("region", ""))
        if sh is None:
            v._layout_cache[key] = None
        else:
            proj = geo.projector(sh["bbox"], g.x0, top, g.cw, bottom - top - g.u(140))

            def path_of(polys):
                p = skia.Path()
                for ring in polys:
                    pts = [proj(x, y) for x, y in ring]
                    p.moveTo(*pts[0])
                    for q in pts[1:]:
                        p.lineTo(*q)
                    p.close()
                return p

            target = path_of(sh["target"])
            v._layout_cache[key] = (path_of([r for c in sh["context"] for r in c]), target, target.computeTightBounds(), sh["name"])
    L = v._layout_cache[key]
    if L is None:
        return
    ctx, target, bounds, name = L
    cx, cy = bounds.centerX(), bounds.centerY()
    zoom = 1.0 + 0.08 * ease_in_out(prog(local, 0.0, 6.0))
    P.c.save()
    P.c.translate(cx, cy)
    P.c.scale(zoom, zoom)
    P.c.translate(-cx, -cy)
    P.c.save()
    P.c.clipRect(skia.Rect.MakeLTRB(0, top - g.u(10), g.w, bottom - g.u(130)))
    a0 = ease_out(prog(local, 0.0, 0.5))
    P.c.drawPath(ctx, skia.Paint(AntiAlias=True, Color=P.color((44, 48, 60), a0)))
    P.c.drawPath(ctx, skia.Paint(AntiAlias=True, Color=P.color((78, 82, 96), a0), Style=skia.Paint.kStroke_Style, StrokeWidth=g.u(2)))
    fill = ease_out(prog(local, 0.9, 0.6))
    P.c.drawPath(target, skia.Paint(AntiAlias=True, Color=P.color(v.accent, 0.85 * fill)))
    draw = ease_in_out(prog(local, 0.2, 1.2))
    if draw > 0:
        P.c.drawPath(target, skia.Paint(AntiAlias=True, Color=P.color(v.accent), Style=skia.Paint.kStroke_Style, StrokeWidth=g.u(5),
                                        PathEffect=skia.TrimPathEffect.Make(0, max(0.001, draw))))
    P.c.restore()
    for k in range(2):  # pulsierende Markierung
        ph = ((local - 1.2) * 0.8 + k * 0.5) % 1.0 if local > 1.2 else 0
        if local > 1.2:
            P.c.drawCircle(cx, cy, g.u(20) + g.u(90) * ph, skia.Paint(AntiAlias=True, Color=P.color(cards.FG, 0.5 * (1 - ph)),
                                                                     Style=skia.Paint.kStroke_Style, StrokeWidth=g.u(4)))
    P.c.drawCircle(cx, cy, g.u(14) * ease_back(prog(local, 1.1, 0.3)), skia.Paint(AntiAlias=True, Color=P.color(cards.FG)))
    P.c.restore()
    a = ease_out(prog(local, 1.0, 0.5))
    P.text(name, g.x0, bottom - g.u(70), lf, cards.FG, a)
    lab = wrap(sf, b.get("label", ""), g.cw)
    if lab:
        P.text(" ".join(lab[0]), g.x0, bottom - g.u(18), sf, cards.MUTED, a)


def versus(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Gegenüberstellung: zwei Flächen kommen von den Seiten, „vs.“ springt dazwischen."""
    skia = P.skia
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:2]
    horizontal = g.w > g.h
    gap = g.u(90)
    if horizontal:
        pw, ph = (g.cw - gap) / 2, min(bottom - top, g.u(460))
        top += (bottom - top - ph) / 2
    else:
        pw, ph = g.cw, min((bottom - top - gap) / 2, g.u(420))
        top += (bottom - top - 2 * ph - gap) / 2
    lf = v.fonts.get("bold", 42)
    for i, it in enumerate(items):
        e = ease_out(prog(local, 0.1 + i * 0.25, 0.6))
        side = -1 if i == 0 else 1
        x = g.x0 + (i * (pw + gap) if horizontal else 0) + side * g.w * 0.6 * (1 - e)
        y = top + (0 if horizontal else i * (ph + gap))
        rgb = _palette(v, i)
        P.rrect(x, y, pw, ph, g.u(22), (40, 43, 52), e)
        P.rrect(x, y, pw, g.u(10), g.u(5), rgb, e)
        P.text(it.get("label", ""), x + g.u(30), y + g.u(40) + lf.getSize(), lf, rgb, e)
        f, lines, lh = fit(v.fonts, "semi", it.get("text", ""), pw - g.u(60), ph - g.u(60) - lf.getSize() * 1.6, (60, 54, 48, 44, 40, 36, 32))
        for k, ln in enumerate(lines):
            P.text(" ".join(ln), x + g.u(30), y + g.u(40) + lf.getSize() * 1.6 + f.getSize() + k * lh, f, cards.FG, e)
    vs = ease_back(prog(local, 0.6, 0.4))
    if vs > 0:
        cx = g.x0 + (pw + gap / 2 if horizontal else g.cw / 2)
        cy = top + (ph / 2 if horizontal else ph + gap / 2)
        r = g.u(54) * vs
        P.c.drawCircle(cx, cy, r, skia.Paint(AntiAlias=True, Color=P.color(cards.FG)))
        vf = v.fonts.get("display", 40)
        P.c.save()
        P.c.translate(cx, cy)
        P.c.scale(max(0.01, vs), max(0.01, vs))
        P.text("vs.", -vf.measureText("vs.") / 2, vf.getSize() * 0.36, vf, cards.BG, 1)
        P.c.restore()


def bubbles(v, P: Painter, b: dict, local: float, t: float) -> None:
    """Sicht der Medienlager: Karten mit Namen der Bubble und ihrer Darstellung erscheinen nacheinander."""
    g = v.g
    top, bottom = frame_area(v, P, b, local)
    items = (b.get("items") or [])[:4]
    cols = 2 if g.w > g.h else 1
    rows = math.ceil(len(items) / cols)
    gap = g.u(30)
    cw = (g.cw - gap * (cols - 1)) / cols
    ch = (bottom - top - gap * (rows - 1)) / rows
    ch = min(ch, g.u(300))
    y0 = top + (bottom - top - rows * ch - gap * (rows - 1)) / 2
    for i, it in enumerate(items):
        e = ease_out(prog(local, 0.15 + i * 0.4, 0.5))
        x = g.x0 + (i % cols) * (cw + gap)
        y = y0 + (i // cols) * (ch + gap) + g.u(30) * (1 - e)
        rgb = _palette(v, i)
        P.rrect(x, y, cw, ch, g.u(20), (40, 43, 52), e)
        h = P.chip(it.get("label", ""), x + g.u(24), y + g.u(22), rgb, cards.BG, 30, a=e)
        f, lines, lh = fit(v.fonts, "semi", it.get("text", ""), cw - g.u(48), ch - h - g.u(60), (44, 40, 36, 32, 30))
        for k, ln in enumerate(lines):
            P.text(" ".join(ln), x + g.u(24), y + g.u(22) + h + g.u(20) + f.getSize() + k * lh, f, cards.FG, e)


def coverage(v, P: Painter, b: dict, local: float, t: float) -> None:
    b2 = dict(b)
    b2.setdefault("title", "Wer berichtet? Quellen je Medienlager")
    bars(v, P, b2, local, t)


DRAW = {"kinetic": kinetic, "number": number, "bars": bars, "line": line, "donut": donut, "icons": icons, "parliament": parliament,
        "steps": steps, "timeline": timeline, "quote": quote, "headlines": headlines, "map": map_, "versus": versus, "bubbles": bubbles,
        "coverage": coverage}
