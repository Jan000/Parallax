"""Faktenkarten als Bild: Carousel aus Titelkarte, (Urteilskarte), Faktenkarten und Abschlusskarte.

Formate:
- 9x16 (1080×1920): TikTok, Reels, Shorts, Storys. Oben, rechts und unten liegen die Bedienelemente der Plattformen
  (Profil, Like-Leiste, Beschreibung) – dort steht kein Text (Schutzzonen).
- 4x5 (1080×1350): Instagram-Feed/Carousel.
- overlay (1080×1920, transparent): zum Einblenden im Videoschnitt; Inhalt auf halbtransparenter Fläche.

Jede Karte trägt Quelle(n) mit Datum, „Stand“ und optional das Creator-Handle, damit sie auch allein geteilt
verständlich und nachprüfbar bleibt.
"""
from __future__ import annotations

import glob
import io
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont


def _find(names: list[str], fallback: str) -> str:
    for n in names:
        hit = glob.glob(f"/usr/share/fonts/**/{n}", recursive=True)
        if hit:
            return hit[0]
    return fallback


FONT = _find(["Inter-Regular.otf", "Inter-Regular.ttf"], "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
BOLD = _find(["Inter-Bold.otf", "Inter-Bold.ttf"], "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
SEMI = _find(["Inter-SemiBold.otf"], BOLD)
DISPLAY = _find(["InterDisplay-Bold.otf"], BOLD)

FORMATS = {  # Breite, Höhe, Schutzränder (links, oben, rechts, unten)
    "9x16": (1080, 1920, (80, 250, 170, 470)),
    "4x5": (1080, 1350, (80, 80, 80, 80)),
    "overlay": (1080, 1920, (80, 250, 170, 470)),
}
STATUS = {
    "belegt": ("BELEGT", (93, 174, 107)),
    "umstritten": ("UMSTRITTEN", (224, 162, 58)),
    "unklar": ("UNKLAR", (150, 150, 160)),
    "meinung": ("MEINUNG", (120, 140, 220)),
}
RATINGS = {  # Einordnung einer Behauptungsprüfung (CLAIM_PROMPT)
    "stimmt": (93, 174, 107),
    "stimmt größtenteils": (140, 180, 90),
    "teils, teils": (224, 162, 58),
    "irreführend": (230, 120, 50),
    "falsch": (215, 75, 70),
    "nicht überprüfbar": (150, 150, 160),
}
BG, FG, MUTED, LINE = (24, 26, 31), (236, 232, 222), (165, 165, 175), (60, 62, 70)
W, H = 1080, 1350  # Standardformat der alten Einzelkarte (Kompatibilität)


@dataclass
class Profile:
    handle: str = ""
    accent: tuple[int, int, int] = (224, 162, 58)


def hex_rgb(h: str | None, default=(224, 162, 58)) -> tuple[int, int, int]:
    h = (h or "").lstrip("#")
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)) if len(h) == 6 else default
    except ValueError:
        return default


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


# ---------------------------------------------------------------- Textumbruch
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


def fit_block(draw, text: str, path: str, width: int, max_h: int, sizes=(96, 84, 76, 68, 60, 54, 48, 42, 38, 34)) -> tuple:
    """Größte Schrift, bei der der Text ohne geteilte Wörter in die Fläche passt → (font, Zeilen, Zeilenhöhe)."""
    for size in sizes:
        f = _font(path, size)
        lines = wrap_px(draw, text, f, width)
        split = any(ln.endswith("-") and not ln.endswith(" -") for ln in lines)
        if len(lines) * size * 1.22 <= max_h and not split:
            return f, lines, int(size * 1.22)
    f = _font(path, sizes[-1])
    lh = int(sizes[-1] * 1.22)
    return f, fit_lines(draw, text, f, width, max(1, max_h // lh)), lh


# ---------------------------------------------------------------- Leinwand
class Canvas:
    def __init__(self, fmt: str, profile: Profile):
        self.fmt = fmt if fmt in FORMATS else "9x16"
        self.w, self.h, (l, t, r, b) = FORMATS[self.fmt]
        self.overlay = self.fmt == "overlay"
        self.img = Image.new("RGBA" if self.overlay else "RGB", (self.w, self.h), (0, 0, 0, 0) if self.overlay else BG)
        self.d = ImageDraw.Draw(self.img)
        self.profile = profile
        self.x0, self.y0, self.x1, self.y1 = l, t, self.w - r, self.h - b
        if self.overlay:  # halbtransparente Fläche hinter dem Inhalt
            self.d.rounded_rectangle([self.x0 - 40, self.y0 - 40, self.x1 + 40, self.y1 + 40], radius=48, fill=(*BG, 232))
        else:
            self.d.rectangle([0, 0, self.w, 14], fill=profile.accent)

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    dy = 0  # senkrechter Versatz des Inhaltsblocks (Zentrierung)

    def text(self, xy, s, font, fill, anchor=None):
        self.d.text((xy[0], xy[1] + self.dy), s, font=font, fill=fill, anchor=anchor)

    def header(self, title: str, index: int, total: int) -> int:
        dy, self.dy = self.dy, 0
        try:
            return self._header(title, index, total)
        finally:
            self.dy = dy

    def _header(self, title: str, index: int, total: int) -> int:
        f = _font(SEMI, 32)
        counter = f"{index}/{total}"
        cw = self.d.textlength(counter, font=f)
        if title:
            self.text((self.x0, self.y0), fit_lines(self.d, title, f, int(self.width - cw - 30), 1)[0], f, MUTED)
        self.text((self.x1, self.y0), counter, f, MUTED, anchor="ra")
        return self.y0 + 80

    def badge(self, y: int, label: str, color, size: int = 40) -> int:
        f = _font(BOLD, size)
        bw = self.d.textlength(label, font=f) + size * 1.5
        hh = int(size * 2)
        self.d.rounded_rectangle([self.x0, y + self.dy, self.x0 + bw, y + hh + self.dy], radius=hh // 2, fill=color)
        self.text((self.x0 + bw / 2, y + hh / 2), label, f, (20, 20, 24), anchor="mm")
        return y + hh + 40

    def lines(self, y: int, lines: list[str], font, lh: int, fill=FG) -> int:
        for ln in lines:
            self.text((self.x0, y), ln, font, fill)
            y += lh
        return y

    def footer(self, sources: list[str], stand: str | None) -> int:
        """Quellen, Stand und Handle am unteren Rand; liefert die Oberkante (Grenze für den Inhalt)."""
        dy, self.dy = self.dy, 0
        try:
            return self._footer(sources, stand)
        finally:
            self.dy = dy

    def _footer(self, sources: list[str], stand: str | None) -> int:
        f = _font(FONT, 30)
        lines = wrap_px(self.d, "Quelle: " + "; ".join(sources[:3]), f, self.width)[:3] if sources else []
        meta = " · ".join(x for x in (f"Stand: {stand}" if stand else "", ) if x)
        handle = self.profile.handle.strip()
        if handle and not handle.startswith("@") and " " not in handle:
            handle = "@" + handle
        rows = len(lines) + (1 if (meta or handle) else 0)
        y = self.y1 - rows * 42
        top = y - 30
        self.d.line([self.x0, top, self.x1, top], fill=LINE, width=2)
        for ln in lines:
            self.text((self.x0, y), ln, f, MUTED)
            y += 42
        if meta:
            self.text((self.x0, y), meta, f, MUTED)
        if handle:
            self.text((self.x1, y), handle, _font(SEMI, 32), self.profile.accent, anchor="ra")
        return top - 30

    def png(self) -> bytes:
        buf = io.BytesIO()
        self.img.save(buf, "PNG", optimize=True)
        return buf.getvalue()


# ---------------------------------------------------------------- Kartentypen
def _cover(c: Canvas, s: dict, stand: str | None) -> None:
    bottom = c.footer([], stand)
    f_label = _font(BOLD, 36)
    y = c.y0 + 40
    c.text((c.x0, y), s.get("label", "KURZ ERKLÄRT"), f_label, c.profile.accent)
    y += 90
    room = bottom - y
    f, lines, lh = fit_block(c.d, s.get("title", ""), DISPLAY, c.width, int(room * 0.55), sizes=(110, 100, 90, 80, 72, 64, 56, 50))
    y = c.lines(y, lines, f, lh)
    if s.get("hook"):
        f2, l2, lh2 = fit_block(c.d, s["hook"], FONT, c.width, bottom - y - 40, sizes=(50, 46, 42, 38, 34))
        y = c.lines(y + 40, l2, f2, lh2, MUTED)
    return y, bottom


def _verdict(c: Canvas, s: dict, stand: str | None, title: str, index: int, total: int) -> None:
    y = c.header(title, index, total)
    bottom = c.footer(s.get("sources") or [], stand)
    c.text((c.x0, y), "BEHAUPTUNG", _font(BOLD, 34), MUTED)
    y += 60
    f, lines, lh = fit_block(c.d, f"„{s.get('claim', '')}“", SEMI, c.width, int((bottom - y) * 0.42), sizes=(60, 54, 48, 44, 40, 36, 32))
    y = c.lines(y, lines, f, lh) + 40
    rating = (s.get("rating") or "").strip()
    color = RATINGS.get(rating.lower(), (150, 150, 160))
    y = c.badge(y, rating.upper(), color, size=48)
    if s.get("summary"):
        f2, l2, lh2 = fit_block(c.d, s["summary"], FONT, c.width, bottom - y, sizes=(46, 42, 38, 34, 30))
        y = c.lines(y, l2, f2, lh2)
    return y, bottom


def _bars(c: Canvas, y: int, bars: list[dict], bottom: int) -> int:
    from app.creator import parties

    bars = [b for b in bars if isinstance(b.get("value"), (int, float))][:5]
    if not bars:
        return y
    bars, is_party = parties.ordered(bars)  # Parteien: reale Sitzordnung und Parteifarben
    row = min(110, (bottom - y) // len(bars))
    if row < 60:
        return y
    vmax = max(abs(b["value"]) for b in bars) or 1
    f_l, f_v = _font(FONT, min(34, row // 3)), _font(BOLD, min(36, row // 3))
    for b in bars:
        c.text((c.x0, y), fit_lines(c.d, str(b.get("label", "")), f_l, c.width, 1)[0], f_l, MUTED)
        by = y + int(row * 0.38)
        bh = int(row * 0.36)
        shown = str(b.get("shown") or b["value"])
        vw = c.d.textlength(shown, font=f_v) + 20
        bw = max(6, int((c.width - vw) * abs(b["value"]) / vmax))
        fill = parties.color(str(b.get("label", ""))) if is_party else c.profile.accent
        dark = is_party and parties.is_dark(fill)
        c.d.rounded_rectangle([c.x0, by + c.dy, c.x0 + bw, by + bh + c.dy], radius=6, fill=fill,
                              outline=(205, 205, 212) if dark else None, width=3 if dark else 0)
        c.text((c.x0 + bw + 14, by + bh / 2), shown, f_v, FG, anchor="lm")
        y += row
    return y


def _fact(c: Canvas, s: dict, stand: str | None, title: str, index: int, total: int) -> None:
    y = c.header(title, index, total)
    bottom = c.footer(s.get("sources") or [], stand)
    label, color = STATUS.get(s.get("status", ""), STATUS["unklar"])
    y = c.badge(y, label, color)
    bars = s.get("bars") or []
    by_h = 70 if s.get("by") and s.get("status") in ("umstritten", "meinung") else 0
    if s.get("big"):
        f_big, l_big, lh_big = fit_block(c.d, s["big"], DISPLAY, c.width, 300, sizes=(150, 130, 110, 96, 84))
        y = c.lines(y, l_big[:2], f_big, lh_big, c.profile.accent) + 20
    bar_h = min(5, len(bars)) * 100 if bars else 0
    f, lines, lh = fit_block(c.d, s.get("text", ""), BOLD, c.width, bottom - y - by_h - bar_h - 20,
                             sizes=(84, 76, 68, 60, 54, 48, 44, 40, 36) if not s.get("big") else (54, 48, 44, 40, 36, 32))
    y = c.lines(y, lines, f, lh)
    if by_h:
        c.text((c.x0, y + 16), f"– {s['by']}"[:70], _font(FONT, 40), MUTED)
        y += by_h
    if bars:
        y = _bars(c, y + 30, bars, bottom)
    return y, bottom


def _end(c: Canvas, s: dict, stand: str | None, title: str, index: int, total: int) -> None:
    y = c.header(title, index, total)
    bottom = c.footer([], stand)
    pts = [p for p in (s.get("points") or []) if p][:3]
    if not pts:  # keine offenen Punkte: stattdessen die Quellen (ohne leere Überschrift)
        c.text((c.x0, y + 20), "QUELLEN", _font(BOLD, 40), c.profile.accent)
        y += 110
        f = _font(FONT, 40)
        names = s.get("sources") or []
        for i, nm in enumerate(names):
            lines = wrap_px(c.d, nm, f, c.width - 50)
            if y + len(lines) * 50 > bottom - 220:
                c.text((c.x0 + 50, y), f"u. a. ({len(names) - i} weitere)", f, MUTED)
                break
            c.text((c.x0, y), "•", f, c.profile.accent)
            for ln in lines:
                c.text((c.x0 + 50, y), ln, f, FG)
                y += 50
            y += 14
        pts = []
    else:
        c.text((c.x0, y + 20), "WAS NOCH OFFEN IST", _font(BOLD, 40), c.profile.accent)
        y += 110
    room = bottom - y - 220
    for p in pts:
        f, lines, lh = fit_block(c.d, p, FONT, c.width - 50, room // max(1, len(pts)) - 20, sizes=(50, 46, 42, 38, 34, 30))
        c.text((c.x0, y), "•", f, c.profile.accent)
        for ln in lines:
            c.text((c.x0 + 50, y), ln, f, FG)
            y += lh
        y += 24
    f2 = _font(SEMI, 42)
    yb = bottom - 120
    for ln in wrap_px(c.d, s.get("note") or "Alle Quellen mit Datum stehen in der Beschreibung.", f2, c.width)[:2]:
        c.text((c.x0, yb), ln, f2, MUTED)
        yb += 54
    return bottom, bottom


def _draw(c: Canvas, slide: dict, title: str, index: int, total: int, stand: str | None) -> tuple[int, int]:
    kind = slide.get("type")
    if kind == "cover":
        return _cover(c, slide, stand)
    if kind == "verdict":
        return _verdict(c, slide, stand, title, index, total)
    if kind == "end":
        return _end(c, slide, stand, title, index, total)
    return _fact(c, slide, stand, title, index, total)


def render_slide(slide: dict, fmt: str, profile: Profile, title: str, index: int, total: int, stand: str | None) -> bytes:
    c = Canvas(fmt, profile)
    if slide.get("type") != "end":
        # Probelauf auf leerer Fläche: Höhe des Inhalts messen, dann im freien Raum etwas oberhalb der Mitte ausrichten
        probe = Canvas(fmt, profile)
        end, bottom = _draw(probe, slide, title, index, total, stand)
        c.dy = max(0, int((bottom - end) * 0.4))
    _draw(c, slide, title, index, total, stand)
    return c.png()


def render(text: str, status: str, by: str, sources: list[str], title: str, index: int, total: int) -> bytes:
    """Einzelne Faktenkarte im alten Format 4:5 (Kompatibilität)."""
    return render_slide({"type": "fact", "text": text, "status": status, "by": by, "sources": sources}, "4x5", Profile(), title, index, total, None)
