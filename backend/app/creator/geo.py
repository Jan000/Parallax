"""Kartenumrisse für animierte Videos (Natural Earth, gemeinfrei; erzeugt mit scripts/build_geo.py).

Länder mit deutschen Namen und die 16 Bundesländer. `find` löst gängige Schreibweisen auf („USA“, „Großbritannien“,
„NRW“ …); `shape` liefert die Umrisse einer Region samt Umgebung (Nachbarländer bzw. Deutschland bei Bundesländern).
"""
from __future__ import annotations

import gzip
import json
import math
import re
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("geo.json.gz")

ALIASES = {
    "usa": "Vereinigte Staaten", "us": "Vereinigte Staaten", "vereinigte staaten von amerika": "Vereinigte Staaten", "amerika": "Vereinigte Staaten",
    "großbritannien": "Vereinigtes Königreich", "uk": "Vereinigtes Königreich", "england": "Vereinigtes Königreich", "britannien": "Vereinigtes Königreich",
    "nrw": "Nordrhein-Westfalen", "bremen": "Freie Hansestadt Bremen", "bawü": "Baden-Württemberg", "brd": "Deutschland",
    "tschechien": "Tschechien", "holland": "Niederlande", "türkei": "Türkei", "russische föderation": "Russland",
    "volksrepublik china": "China", "südkorea": "Südkorea", "nordkorea": "Nordkorea", "palästina": "Palästina",
}


@lru_cache(maxsize=1)
def data() -> dict:
    with gzip.open(PATH, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def names() -> list[str]:
    d = data()
    return sorted(set(d["countries"]) | set(d["states"]))


def find(name: str) -> tuple[str, str] | None:
    """Region zu einem Namen → (Art „country“/„state“, offizieller Name) oder None."""
    d = data()
    n = _norm(name)
    n = _norm(ALIASES.get(n, n))
    for kind, key in (("state", "states"), ("country", "countries")):
        for nm in d[key]:
            if _norm(nm) == n:
                return kind, nm
    for nm, v in d["countries"].items():  # englischer Name oder ISO-Code
        if _norm(v.get("en", "")) == n or _norm(v.get("iso", "")) == n:
            return "country", nm
    return None


def _bbox(polys: list) -> tuple[float, float, float, float]:
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def shape(name: str) -> dict | None:
    """{name, kind, target: [Ringe], context: [[Ringe] je Nachbar], bbox (Ausschnitt)} – Koordinaten in Grad (lon, lat)."""
    hit = find(name)
    if not hit:
        return None
    kind, nm = hit
    d = data()
    if kind == "state":
        target = d["states"][nm]["polys"]
        context = [v["polys"] for k, v in d["states"].items() if k != nm]
    else:
        target = d["countries"][nm]["polys"]
        # Festland (größter Ring) bestimmt den Ausschnitt; ferne Überseegebiete stören sonst
        main = max(target, key=lambda r: abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]))))
        bx = _bbox([main])
        context = []
        for k, v in d["countries"].items():
            if k == nm:
                continue
            b = _bbox(v["polys"])
            if b[2] > bx[0] - 15 and b[0] < bx[2] + 15 and b[3] > bx[1] - 10 and b[1] < bx[3] + 10:
                context.append(v["polys"])
        target_box = bx
    if kind == "state":
        target_box = _bbox(target)
    # Ausschnitt: Ziel mit Rand, mindestens so groß, dass Umgebung erkennbar ist
    x0, y0, x1, y1 = target_box
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 0.8)
    pad = 0.6 if kind == "state" else 0.35
    box = (x0 - w * pad, y0 - h * pad, x1 + w * pad, y1 + h * pad)
    if kind == "state":  # Bundesland: ganz Deutschland zeigen
        gx = _bbox([p for v in d["states"].values() for p in v["polys"]])
        box = (min(box[0], gx[0] - 0.3), min(box[1], gx[1] - 0.3), max(box[2], gx[2] + 0.3), max(box[3], gx[3] + 0.3))
    return {"name": nm, "kind": kind, "target": target, "context": context, "bbox": box}


def projector(bbox: tuple[float, float, float, float], x: float, y: float, w: float, h: float):
    """Equirektangulär mit Breitenkorrektur, eingepasst in das Rechteck (x, y, w, h) → f(lon, lat) = (px, py)."""
    lon0, lat0, lon1, lat1 = bbox
    k = math.cos(math.radians((lat0 + lat1) / 2))
    bw, bh = (lon1 - lon0) * k, (lat1 - lat0)
    s = min(w / bw, h / bh)
    ox, oy = x + (w - bw * s) / 2, y + (h - bh * s) / 2

    def f(lon: float, lat: float) -> tuple[float, float]:
        return ox + (lon - lon0) * k * s, oy + (lat1 - lat) * s

    return f


def _main_box(polys: list) -> tuple[float, float, float, float]:
    """Ausschnitt des Festlands (größter Ring) – ferne Überseegebiete stören sonst."""
    main = max(polys, key=lambda r: abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]))))
    return _bbox([main])


def _pad(box, k: float, min_w: float = 1.0, min_h: float = 0.8):
    x0, y0, x1, y1 = box
    w, h = max(x1 - x0, min_w), max(y1 - y0, min_h)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - w / 2 * (1 + 2 * k), cy - h / 2 * (1 + 2 * k), cx + w / 2 * (1 + 2 * k), cy + h / 2 * (1 + 2 * k)


def _union(boxes):
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _hits(b, box) -> bool:
    return b[2] > box[0] and b[0] < box[2] and b[3] > box[1] and b[1] < box[3]


def scene(names_: list[str]) -> dict | None:
    """Kartenszene für eine oder mehrere Regionen (Kameraflug): {names, targets: [[Ringe] je Region], context: [[Ringe]],
    wide: Weitwinkel-Ausschnitt (Start), views: Ausschnitt je Region} – Koordinaten in Grad (lon, lat)."""
    d = data()
    hits: list[tuple[str, str]] = []
    for nm in names_:
        h = find(nm) if nm else None
        if h and h not in hits:
            hits.append(h)
    if not hits:
        return None
    targets, views = [], []
    for kind, nm in hits[:4]:
        polys = d["states" if kind == "state" else "countries"][nm]["polys"]
        targets.append(polys)
        views.append(_pad(_bbox(polys) if kind == "state" else _main_box(polys), 0.45 if kind == "state" else 0.3))
    u = _union(views)
    if any(k == "state" for k, _ in hits):
        gx = _bbox([p for v in d["states"].values() for p in v["polys"]])
        wide = _pad(_union([u, gx]), 0.12)
    else:
        wide = _pad(u, 1.0, 8, 6)
    wide = (max(-180.0, wide[0]), max(-58.0, wide[1]), min(180.0, wide[2]), min(82.0, wide[3]))
    names_t = {nm for _k, nm in hits}
    context = []
    if any(k == "state" for k, _ in hits):
        context += [v["polys"] for k, v in d["states"].items() if k not in names_t]
    for k, v in d["countries"].items():
        if k in names_t or (k == "Deutschland" and any(kk == "state" for kk, _ in hits)):
            continue
        if _hits(_bbox(v["polys"]), wide):
            context.append(v["polys"])
    return {"names": [nm for _k, nm in hits[:4]], "targets": targets, "context": context, "wide": wide, "views": views}
