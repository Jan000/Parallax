"""Faktenkarten als Bild (1080×1350, Hochformat für Reels/TikTok/Instagram) mit Status und Quelle."""
from __future__ import annotations

import io
import textwrap

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
STATUS = {
    "belegt": ("BELEGT", (93, 174, 107)),
    "umstritten": ("UMSTRITTEN", (224, 162, 58)),
    "unklar": ("UNKLAR", (150, 150, 160)),
    "meinung": ("MEINUNG", (120, 140, 220)),
}
BG, FG, MUTED = (24, 26, 31), (236, 232, 222), (160, 160, 170)


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def wrap_px(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    """Zeilenumbruch nach Pixelbreite, nur an Wortgrenzen (überlange Einzelwörter werden notfalls geteilt)."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        cand = f"{cur} {word}".strip()
        if draw.textlength(cand, font=font) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        while draw.textlength(word, font=font) > width:  # Einzelwort breiter als die Zeile
            cut = len(word)
            while cut > 1 and draw.textlength(word[:cut] + "-", font=font) > width:
                cut -= 1
            lines.append(word[:cut] + "-")
            word = word[cut:]
        cur = word
    if cur:
        lines.append(cur)
    return lines


def fit_lines(draw: ImageDraw.ImageDraw, text: str, font, width: int, max_lines: int) -> list[str]:
    """Wie wrap_px, aber höchstens max_lines Zeilen; Rest mit „…“ abgekürzt."""
    lines = wrap_px(draw, text, font, width)
    if len(lines) <= max_lines:
        return lines
    last = lines[max_lines - 1]
    while last and draw.textlength(last + " …", font=font) > width:
        last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
    return lines[: max_lines - 1] + [last + " …"]


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    return wrap_px(draw, text, font, width)


def render(text: str, status: str, by: str, sources: list[str], title: str, index: int, total: int) -> bytes:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    label, color = STATUS.get(status, STATUS["unklar"])
    d.rectangle([0, 0, W, 18], fill=color)
    # Kopf: Thema + Zähler
    f_small = _font(FONT, 34)
    counter = f"{index}/{total}"
    cw = d.textlength(counter, font=f_small)
    d.text((80, 90), fit_lines(d, title, f_small, int(W - 160 - cw - 30), 1)[0] if title else "", font=f_small, fill=MUTED)
    d.text((W - 80, 90), counter, font=f_small, fill=MUTED, anchor="ra")
    # Status-Badge
    f_badge = _font(BOLD, 40)
    bw = d.textlength(label, font=f_badge) + 60
    d.rounded_rectangle([80, 190, 80 + bw, 270], radius=40, fill=color)
    d.text((80 + bw / 2, 230), label, font=f_badge, fill=(20, 20, 24), anchor="mm")
    # Aussage: Schriftgröße so wählen, dass der Text passt
    for size in (84, 76, 68, 60, 54, 48, 42, 36):
        f_main = _font(BOLD, size)
        lines = wrap_px(d, text, f_main, W - 160)
        split_word = any(ln.endswith("-") and not ln.endswith(" -") for ln in lines)  # Wort musste geteilt werden → kleiner
        if len(lines) * size * 1.25 <= 700 and not split_word:
            break
    y = 340
    for ln in lines:
        d.text((80, y), ln, font=f_main, fill=FG)
        y += int(size * 1.25)
    if by and status in ("umstritten", "meinung"):
        d.text((80, y + 20), f"– {by}"[:60], font=_font(FONT, 40), fill=MUTED)
    # Fuß: Quellen
    f_src = _font(FONT, 32)
    src = "Quelle: " + "; ".join(sources[:3]) if sources else "Quelle: siehe Beschreibung"
    src_lines = _wrap(d, src, f_src, W - 160)[:3]
    yb = H - 90 - len(src_lines) * 44
    d.line([80, yb - 30, W - 80, yb - 30], fill=(60, 62, 70), width=2)
    for ln in src_lines:
        d.text((80, yb), ln, font=f_src, fill=MUTED)
        yb += 44
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
