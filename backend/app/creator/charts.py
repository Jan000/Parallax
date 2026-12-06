"""Grafiken zum Teilen (PNG, 1080 breit): Bubble-Abdeckung einer Story, Zeitachse einer Themen-Analyse,
Berichterstattung über einen Akteur. Einheitlicher Stil mit Quelle und Stand."""
from __future__ import annotations

import io
import re
import textwrap
from datetime import UTC, datetime

from PIL import Image, ImageDraw, ImageFont

from app.creator.cards import BOLD, FONT, fit_lines

W = 1080
BG, FG, MUTED, GRID = (24, 26, 31), (236, 232, 222), (160, 160, 170), (60, 62, 70)


def _f(path: str, size: int):
    return ImageFont.truetype(path, size)


def _hex(c: str | None) -> tuple[int, int, int]:
    c = (c or "#888888").lstrip("#")[:6]
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (136, 136, 136)


def _title(d: ImageDraw.ImageDraw, title: str, subtitle: str, y: int = 70) -> int:
    f = _f(BOLD, 50)
    for ln in fit_lines(d, title, f, W - 140, 3):
        d.text((70, y), ln, font=f, fill=FG)
        y += 64
    for ln in fit_lines(d, subtitle, _f(FONT, 30), W - 140, 2):
        d.text((70, y + 6), ln, font=_f(FONT, 30), fill=MUTED)
        y += 40
    return y + 30


def _footer(img: Image.Image, d: ImageDraw.ImageDraw, text: str) -> None:
    h = img.height
    d.line([70, h - 110, W - 70, h - 110], fill=GRID, width=2)
    for i, ln in enumerate(fit_lines(d, text, _f(FONT, 26), W - 140, 2)):
        d.text((70, h - 90 + i * 36), ln, font=_f(FONT, 26), fill=MUTED)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def bars(title: str, subtitle: str, rows: list[tuple[str, str | None, float, str]], footer: str, max_value: float | None = None) -> bytes:
    """Horizontale Balken: (Beschriftung, Farbe, Wert, Wert-Text)."""
    h = 380 + len(rows) * 96 + 160
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    y = _title(d, title, subtitle)
    mx = max_value or max((r[2] for r in rows), default=1) or 1
    f_lab, f_val = _f(FONT, 34), _f(BOLD, 32)
    # Platz für die längste Wert-Beschriftung rechts neben dem Balken freihalten
    room = max((d.textlength(r[3], font=f_val) for r in rows), default=0) + 40
    track = max(200, int(W - 140 - room))
    for label, color, value, vtext in rows:
        d.text((70, y), label, font=f_lab, fill=FG)
        y += 46
        bw = int(track * (value / mx)) if value > 0 else 0
        d.rounded_rectangle([70, y, 70 + max(bw, 6), y + 30], radius=8, fill=_hex(color) if value > 0 else GRID)
        d.text((70 + max(bw, 6) + 18, y - 2), vtext, font=f_val, fill=FG if value > 0 else MUTED)
        y += 50
    _footer(img, d, footer)
    return _png(img)


def timeline(title: str, subtitle: str, events: list[tuple[str, str]], footer: str) -> bytes:
    f_txt = _f(FONT, 32)
    scratch = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    x_line, date_w = 300, 210
    text_w = W - 70 - (x_line + 40)
    def date_lines(dt: str) -> tuple[list[str], ImageFont.FreeTypeFont]:
        # Datum nie mitten in der Zahl trennen: nach dem Bereichsstrich umbrechen, sonst kleinere Schrift
        dt = re.sub(r"\s*([–-])\s*(?=\d)", r"\1 ", dt)
        for size in (30, 26, 22):
            f = _f(BOLD, size)
            lines = fit_lines(scratch, dt, f, date_w, 3)
            if not any(ln.endswith("-") for ln in lines):
                return lines, f
        return lines, f

    wrapped = [(*date_lines(dt), fit_lines(scratch, tx, f_txt, text_w, 6)) for dt, tx in events[:14]]
    h = 380 + sum(44 + max(len(dl) * 38, len(tl) * 42) for dl, _f2, tl in wrapped) + 160
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    y = _title(d, title, subtitle)
    top = y
    for dl, fd, tl in wrapped:
        d.ellipse([x_line - 11, y + 8, x_line + 11, y + 30], fill=(224, 162, 58))
        for i, part in enumerate(dl):
            d.text((70, y + i * 38), part, font=fd, fill=FG)
        for i, ln in enumerate(tl):
            d.text((x_line + 40, y + i * 42), ln, font=f_txt, fill=FG)
        y += 44 + max(len(dl) * 38, len(tl) * 42)
    d.line([x_line, top + 20, x_line, y - 44], fill=GRID, width=4)
    _footer(img, d, footer)
    return _png(img)


def stand() -> str:
    return datetime.now(UTC).astimezone().strftime("%d.%m.%Y %H:%M")
