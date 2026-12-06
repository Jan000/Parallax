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


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    for chars in range(40, 8, -1):
        lines = textwrap.wrap(text, chars)
        if all(draw.textlength(ln, font=font) <= width for ln in lines):
            return lines
    return textwrap.wrap(text, 10)


def render(text: str, status: str, by: str, sources: list[str], title: str, index: int, total: int) -> bytes:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    label, color = STATUS.get(status, STATUS["unklar"])
    d.rectangle([0, 0, W, 18], fill=color)
    # Kopf: Thema + Zähler
    f_small = _font(FONT, 34)
    d.text((80, 90), title[:48] + ("…" if len(title) > 48 else ""), font=f_small, fill=MUTED)
    d.text((W - 80, 90), f"{index}/{total}", font=f_small, fill=MUTED, anchor="ra")
    # Status-Badge
    f_badge = _font(BOLD, 40)
    bw = d.textlength(label, font=f_badge) + 60
    d.rounded_rectangle([80, 190, 80 + bw, 270], radius=40, fill=color)
    d.text((80 + bw / 2, 230), label, font=f_badge, fill=(20, 20, 24), anchor="mm")
    # Aussage: Schriftgröße so wählen, dass der Text passt
    for size in (84, 76, 68, 60, 54, 48, 42):
        f_main = _font(BOLD, size)
        lines = _wrap(d, text, f_main, W - 160)
        if len(lines) * size * 1.25 <= 700:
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
