"""Parteien in Grafiken: reale Parteifarben und reale Reihenfolge (Sitzordnung im Plenum, von links nach rechts).

Die KI wählt weder Farben noch Reihenfolge: Sobald eine Grafik (Sitzverteilung, Balken, Vergleich) nur Parteien zeigt,
ordnet der Renderer sie wie im Parlament und färbt sie in den üblichen Parteifarben (wie in Wahlgrafiken von ARD/ZDF).
So sieht jede Partei in jedem Video gleich aus und keine wird durch Platz oder Akzentfarbe hervorgehoben.

Reihenfolge: Bundestag/Landtage nach der Sitzordnung (Linke, BSW, SPD, Grüne, SSW, CDU/CSU, Freie Wähler, FDP, AfD),
Europäisches Parlament nach Fraktionen, Österreich und USA ebenso von links nach rechts im Plenum; „Sonstige“ und
„fraktionslos“ stehen am Ende.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Party:
    key: str
    rgb: tuple[int, int, int]
    order: int


# (Muster, Schlüssel, Farbe, Platz von links). Muster werden auf den kleingeschriebenen Namen angewandt.
_TABLE: list[tuple[str, str, tuple[int, int, int], int]] = [
    # Deutschland
    (r"\bdie linke\b|^linke\b|\blinkspartei\b|\blinke\b(?!.*(mitte|flügel))", "linke", (190, 48, 117), 10),
    (r"\bbsw\b|bündnis sahra wagenknecht", "bsw", (121, 35, 80), 15),
    (r"\bspd\b|sozialdemokrat", "spd", (227, 0, 15), 20),
    (r"\bgrüne\b|\bgrünen\b|bündnis ?90", "gruene", (70, 150, 43), 30),
    (r"\bssw\b|südschleswig", "ssw", (0, 60, 143), 35),
    (r"\bvolt\b", "volt", (80, 35, 121), 37),
    (r"\bcdu ?/ ?csu\b|(?<!europäische )\bunion\b|\bcdu\b|\bcsu\b", "union", (24, 24, 26), 40),
    (r"\bfreie wähler\b|\bfw\b", "fw", (247, 168, 0), 45),
    (r"\bfdp\b|freie demokraten", "fdp", (255, 237, 0), 50),
    (r"\bafd\b|alternative für deutschland", "afd", (0, 158, 224), 60),
    # Österreich
    (r"\bspö\b", "spoe", (227, 0, 15), 20),
    (r"\bneos\b", "neos", (232, 65, 136), 38),
    (r"\bövp\b", "oevp", (99, 195, 208), 42),
    (r"\bfpö\b", "fpoe", (0, 93, 168), 60),
    # Europäisches Parlament (Fraktionen)
    (r"gue/ngl|\blinke im ep\b|die linke im europäischen", "ep_linke", (139, 26, 26), 110),
    (r"\bs&d\b|sozialdemokraten im ep|progressive allianz", "ep_sd", (240, 0, 28), 120),
    (r"grüne/efa|greens/efa", "ep_gruene", (87, 180, 95), 130),
    (r"\brenew\b", "ep_renew", (255, 215, 0), 140),
    (r"\bevp\b|\bepp\b|europäische volkspartei", "ep_evp", (51, 153, 255), 150),
    (r"\bekr\b|\becr\b", "ep_ekr", (0, 84, 165), 160),
    (r"patrioten für europa|\bpfe\b", "ep_pfe", (32, 43, 91), 170),
    (r"\besn\b|europa der souveränen nationen", "ep_esn", (14, 59, 100), 180),
    # USA
    (r"\bdemokrat(en|ische partei)\b|\bdemocrats?\b", "dem", (0, 21, 188), 210),
    (r"\brepublikaner\b|\brepublicans?\b|\bgop\b", "rep", (233, 20, 29), 220),
    # Rest
    (r"\bsonstige\b|\bandere\b|\bübrige\b", "sonstige", (150, 150, 158), 900),
    (r"fraktionslos|\bparteilos", "fraktionslos", (120, 120, 128), 910),
]
_COMPILED = [(re.compile(p), k, rgb, o) for p, k, rgb, o in _TABLE]


def match(label: str | None) -> Party | None:
    """Partei zu einer Bezeichnung („CDU/CSU“, „Bündnis 90/Die Grünen“, „AfD-Fraktion“ …) oder None."""
    s = (label or "").lower().replace("–", "-")
    if not s.strip():
        return None
    for rx, key, rgb, order in _COMPILED:
        if rx.search(s):
            return Party(key, rgb, order)
    return None


def all_parties(items: list[dict], key: str = "label") -> bool:
    """Zeigt die Grafik ausschließlich Parteien (dann gelten reale Farben und Reihenfolge)?"""
    return bool(items) and all(match(str(it.get(key, ""))) for it in items)


def ordered(items: list[dict], key: str = "label") -> tuple[list[dict], bool]:
    """Nur Parteien → nach Sitzordnung sortiert (stabil) und True; sonst unverändert und False."""
    if not all_parties(items, key):
        return items, False
    return sorted(items, key=lambda it: match(str(it.get(key, ""))).order), True


def color(label: str | None) -> tuple[int, int, int] | None:
    p = match(label)
    return p.rgb if p else None


def in_text(text: str | None) -> tuple[int, int, int] | None:
    """Parteifarbe für eine Rolle wie „Bundeskanzler, CDU“ (erste erkannte Partei im Text)."""
    return color(text)


def is_dark(rgb) -> bool:
    """Sehr dunkle Farbe (CDU/CSU-Schwarz): auf dunklem Grund mit hellem Rand zeichnen."""
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 60


def readable(rgb) -> tuple[int, int, int]:
    """Parteifarbe als Textfarbe auf dunklem Grund (Schwarz/Dunkelblau aufhellen)."""
    r, g, b = rgb
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lum >= 95:
        return rgb
    k = (110 - lum) / 255 + 0.35
    return tuple(int(x + (235 - x) * min(0.8, k)) for x in rgb)
