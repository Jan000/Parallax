"""Kartendaten für animierte Creator-Videos aus Natural Earth (gemeinfrei) erzeugen.

Eingabe: ne_50m_admin_0_countries.geojson und ne_10m_admin_1_states_provinces.geojson
(https://github.com/nvkelso/natural-earth-vector/tree/master/geojson).
Ausgabe: backend/app/creator/geo.json.gz – Länder (deutsche Namen, ISO-Code) und die 16 Bundesländer,
vereinfacht (Douglas-Peucker) und auf 3 Nachkommastellen gerundet.

    python scripts/build_geo.py <countries.geojson> <states.geojson>
"""
import gzip
import json
import sys
from pathlib import Path


def dp(pts, tol):
    if len(pts) < 4:
        return pts
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = (dx * dx + dy * dy) ** 0.5 or 1e-12
    dmax, idx = 0.0, 0
    for i in range(1, len(pts) - 1):
        x, y = pts[i]
        d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
        if d > dmax:
            dmax, idx = d, i
    if dmax > tol:
        return dp(pts[: idx + 1], tol)[:-1] + dp(pts[idx:], tol)
    return [pts[0], pts[-1]]


def area(ring):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))) / 2


def polys(geom, tol, min_area):
    rings = [p[0] for p in geom["coordinates"]] if geom["type"] == "MultiPolygon" else [geom["coordinates"][0]]
    out = []
    for r in rings:
        if area(r) < min_area:
            continue
        s = dp(r, tol)
        if len(s) >= 4:
            out.append([[round(x, 3), round(y, 3)] for x, y in s])
    if not out and rings:  # sehr kleine Länder: größten Ring behalten
        r = max(rings, key=area)
        out.append([[round(x, 3), round(y, 3)] for x, y in r])
    return out


def main(countries_path, states_path):
    out = {"countries": {}, "states": {}}
    for f in json.load(open(countries_path))["features"]:
        p = f["properties"]
        name = p.get("NAME_DE") or p.get("NAME")
        out["countries"][name] = {"iso": p.get("ISO_A3") if p.get("ISO_A3") != "-99" else p.get("ADM0_A3"),
                                  "en": p.get("NAME"), "polys": polys(f["geometry"], 0.03, 0.02)}
    for f in json.load(open(states_path))["features"]:
        p = f["properties"]
        if p.get("adm0_a3") != "DEU":
            continue
        name = p.get("name_de") or p.get("name")
        out["states"][name] = {"country": "Deutschland", "polys": polys(f["geometry"], 0.008, 0.002)}
    dest = Path(__file__).resolve().parents[1] / "backend/app/creator/geo.json.gz"
    with gzip.open(dest, "wt", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print(dest, dest.stat().st_size, len(out["countries"]), "Länder", sorted(out["states"]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
