"""Einblicke ohne KI-Kosten: Aufmerksamkeit je Bubble (Dachthemen bzw. Namen) und Ko-Nennungen von Akteuren.

Neutralität: Die Werte beschreiben nur, wie viel Anteil ihrer Berichterstattung eine Bubble einem Thema gibt –
im Vergleich zum Durchschnitt aller Bubbles. Keine Wertung, ob das „zu viel“ oder „zu wenig“ ist.
"""
from __future__ import annotations

import collections
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

# Glättung: so viele „gedachte“ Artikel je Bubble mit Durchschnittsverteilung. Hält kleine Bubbles
# (z. B. ~100 eingeordnete Artikel/Woche) davon ab, wegen weniger Artikel extrem auszuschlagen.
PRIOR_N = 60
MIN_TOTAL = 15  # Themen/Namen mit weniger Artikeln im Zeitraum sind zu dünn für einen Vergleich

_PERSON = re.compile(r"^[A-ZÄÖÜ][\w'’.-]+(?: (?:(?:von|van|de|der|den|da|di|du|le|la|al|bin|zu) )*[A-ZÄÖÜ][\w'’.-]+)+$")


# Wörter, die auf Institutionen, Orte oder Ereignisse statt auf Personen hindeuten
_NOT_PERSON = {
    "landtag", "bundestag", "bundesrat", "union", "partei", "regierung", "ministerium", "gericht", "bundesverfassungsgericht",
    "kommission", "parlament", "rat", "bank", "verband", "stiftung", "institut", "universität", "fc", "sc", "sv", "vfb", "vfl",
    "bayern", "münchen", "dortmund", "new", "los", "san", "saint", "st.", "nations", "staaten", "republik", "bundesrepublik",
    "weißes", "weiße", "haus", "house", "kreml", "pentagon", "gipfel", "wahl", "krieg", "zeitung", "news", "tv", "online",
    "vereinigte", "vereinten", "europäische", "europäischen", "deutsche", "deutschen", "bundesliga", "liga", "cup", "airport",
    "die", "der", "das", "eintracht", "borussia", "university", "college", "prag", "abu", "hong", "jazeera", "polizei", "linke",
    "grünen", "inter", "mailand", "real", "atlético", "analysis", "engagement", "group", "inc", "ag", "gmbh",
}
# Allerweltswörter, die die Erkennung als Namen liefert, aber keine Akteure sind
_GENERIC = {"Partei", "Parteien", "Regierung", "Bundesregierung", "Land", "Länder", "Stadt", "Staat", "Bund", "Polizei", "Menschen",
            "Zeit", "Mann", "Frau", "Kinder", "Opposition", "Koalition", "Fraktion", "Ministerium", "Gericht", "Bürger", "Politik"}
_PARTICLES = {"von", "van", "de", "der", "den", "da", "di", "du", "le", "la", "al", "bin", "zu", "und", "of"}


def is_clean_name(e: str) -> bool:
    """Erkannter Name ohne Satzbruchstücke: großer Anfang, kleingeschriebene Wörter nur als Namenspartikel."""
    if len(e) <= 2 or not e[:1].isupper() or e in _GENERIC:
        return False
    return all(t[:1].isupper() or t in _PARTICLES or not t[:1].isalpha() for t in e.split())


def is_person_like(name: str) -> bool:
    """Grobe Heuristik ohne NER-Typen: mindestens zwei großgeschriebene Wörter (z. B. „Ulrich Siegmund“),
    keine Institutions-/Ortswörter, keine Abkürzungen, keine Adjektivformen wie „Magdeburger“/„Europäischen“."""
    if not _PERSON.match(name) or any(ch.isdigit() for ch in name) or len(name) > 40:
        return False
    toks = name.split()
    # Namenspartikel mitten im Namen („von der Leyen“) nicht als Artikel („Die Linke“) werten
    if len(toks) > 4 or any(t.lower() in _NOT_PERSON for i, t in enumerate(toks) if i == 0 or t not in _PARTICLES):
        return False
    if any(len(t) >= 2 and t.isupper() for t in toks):  # FC, USA, EU …
        return False
    first = toks[0].lower()
    return not first.endswith(("ischen", "ische", "ischer", "burger", "berger", "länder", "ländische"))


def index_matrix(counts: dict[tuple[str, int], int], bubble_totals: dict[int, int], rows: list[str]) -> dict:
    """Je Zeile × Bubble: Anteil an der Berichterstattung der Bubble und Verhältnis zum Bubble-Durchschnitt.

    counts[(zeile, bubble)] = Artikel; bubble_totals[bubble] = Artikel der Bubble im Bezugsrahmen.
    Bezug ist der ungewichtete Mittelwert der (geglätteten) Bubble-Anteile – jede Bubble zählt gleich,
    egal wie viele Medien sie umfasst.
    """
    bubbles = [b for b, n in bubble_totals.items() if n > 0]
    grand = sum(bubble_totals[b] for b in bubbles) or 1
    out = {}
    for r in rows:
        pooled = sum(counts.get((r, b), 0) for b in bubbles) / grand
        shares = {b: (counts.get((r, b), 0) + PRIOR_N * pooled) / (bubble_totals[b] + PRIOR_N) for b in bubbles}
        mean = sum(shares.values()) / len(shares) if shares else 0
        out[r] = {
            b: {
                "n": counts.get((r, b), 0),
                "share": counts.get((r, b), 0) / bubble_totals[b],
                "index": (shares[b] / mean) if mean > 0 else 1.0,
            }
            for b in bubbles
        }
    return out


def canonical_names(freq: collections.Counter, top: int = 400) -> dict[str, str]:
    """Kurzformen auf volle Namen abbilden: „Siegmund“ → „Ulrich Siegmund“, wenn der volle Name häufig ist.

    Nur eindeutige Fälle (genau ein häufiger voller Name endet auf das Wort), sonst bleibt die Kurzform.
    """
    common = [n for n, _ in freq.most_common(top)]
    full = [n for n in common if " " in n]
    alias = {}
    for n in common:  # Genitiv: „Siegmunds“ → „Siegmund“, wenn es die Grundform gibt
        if n.endswith("s") and n[:-1] in freq:
            alias[n] = n[:-1]
    for n in common:
        if " " in n or len(n) < 4:
            continue
        hits = sorted((f for f in full if f.endswith(" " + n)), key=lambda f: -freq[f])
        # eindeutig oder klar dominierend (≥ 3× häufiger als der zweite Kandidat)
        if hits and (len(hits) == 1 or freq[hits[0]] >= 3 * freq[hits[1]]):
            alias[n] = hits[0]
    # Ketten auflösen: „Siegmunds“ → „Siegmund“ → „Ulrich Siegmund“
    return {k: alias.get(v, v) for k, v in alias.items()}


def cooccurrence(entity_lists: list[list[str]], center: str, limit: int = 12) -> dict:
    """Ko-Nennungen um [center]: Knoten (häufigste Mitgenannte) und Kanten zwischen allen Knoten.

    entity_lists = Entitäten je Artikel, in dem [center] vorkommt. Kantengewicht = Artikel mit beiden Namen.
    """
    def other(e: str) -> bool:
        return e != center and e not in center and center not in e

    sets = [{e for e in ents if is_clean_name(e)} for ents in entity_lists]
    freq = collections.Counter(e for st in sets for e in st)
    alias = canonical_names(freq)
    # erst vereinheitlichen, dann das Zentrum samt Varianten (Kurzform, Genitiv) entfernen
    sets = [{alias.get(e, e) for e in st} for st in sets]
    sets = [{e for e in st if other(e)} for st in sets]
    freq = collections.Counter(e for st in sets for e in st)
    nodes = [e for e, _ in freq.most_common(limit)]
    idx = set(nodes)
    pair = collections.Counter()
    for st in sets:
        inter = sorted(st & idx)
        for i, a in enumerate(inter):
            for b in inter[i + 1:]:
                pair[(a, b)] += 1
    edges = [{"a": center, "b": n, "weight": freq[n]} for n in nodes]
    edges += [{"a": a, "b": b, "weight": w} for (a, b), w in pair.items() if w >= 2]
    return {"center": center, "articles": len(entity_lists), "nodes": [{"name": n, "count": freq[n]} for n in nodes], "edges": edges}


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


async def _bubbles(s) -> list[dict]:
    rows = (await s.execute(text("select id, slug, name, color from bubbles order by sort"))).all()
    return [{"id": r[0], "slug": r[1], "name": r[2], "color": r[3]} for r in rows]


async def topics(s, days: int = 7, category: str | None = None, limit: int = 25) -> dict:
    """Heatmap Dachthemen × Bubbles. Bezug: alle einem Dachthema zugeordneten Artikel der Bubble im Zeitraum."""
    params = {"since": _since(days)}
    base = (
        "from articles a join sources src on src.id = a.source_id join stories st on st.id = a.story_id "
        "join story_groups g on g.id = st.group_id "
        "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate'"
    )
    totals = dict((await s.execute(text(f"select src.bubble_id, count(*) {base} group by 1"), params)).all())
    cat_sql = " and g.category = :cat" if category else ""
    if category:
        params["cat"] = category
    rows = (await s.execute(text(
        f"select g.id, g.label, g.category, src.bubble_id, count(*) {base}{cat_sql} group by 1, 2, 3, 4"), params)).all()
    per = collections.Counter()
    meta = {}
    counts = {}
    for gid, label, cat, bid, n in rows:
        key = str(gid)
        counts[(key, bid)] = n
        per[key] += n
        meta[key] = {"id": gid, "label": label, "category": cat}
    keys = [k for k, n in per.most_common(limit) if n >= MIN_TOTAL]
    m = index_matrix(counts, totals, keys)
    return {
        "days": days, "kind": "topics", "bubbles": await _bubbles(s),
        "bubble_totals": {str(b): n for b, n in totals.items()},
        "rows": [{**meta[k], "total": per[k], "cells": {str(b): v for b, v in m[k].items()}} for k in keys],
        "categories": sorted({v["category"] for v in meta.values() if v["category"]}),
        "note": "Anteil = Artikel zum Dachthema je eingeordnete Artikel der Bubble. Vergleich mit dem Durchschnitt aller Bubbles "
                "(jede Bubble zählt gleich, kleine Bubbles leicht geglättet). Beschreibt Aufmerksamkeit, keine Bewertung.",
    }


async def names(s, days: int = 7, persons_only: bool = True, limit: int = 25) -> dict:
    """Heatmap Namen (Personen bzw. alle erkannten Namen) × Bubbles. Bezug: alle Artikel der Bubble im Zeitraum."""
    rows = (await s.execute(text(
        "select src.bubble_id, a.entities from articles a join sources src on src.id = a.source_id "
        "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate'"), {"since": _since(days)})).all()
    totals = collections.Counter(b for b, _ in rows)
    freq = collections.Counter(e for _, ents in rows for e in set(ents or []) if is_clean_name(e))
    alias = canonical_names(freq)
    counts = collections.Counter()
    per = collections.Counter()
    for bid, ents in rows:
        for e in {alias.get(e, e) for e in (ents or []) if is_clean_name(e)}:
            if persons_only and not is_person_like(e):
                continue
            counts[(e, bid)] += 1
            per[e] += 1
    keys = [k for k, n in per.most_common(limit) if n >= MIN_TOTAL]
    m = index_matrix(dict(counts), dict(totals), keys)
    return {
        "days": days, "kind": "names", "persons_only": persons_only, "bubbles": await _bubbles(s),
        "bubble_totals": {str(b): n for b, n in totals.items()},
        "rows": [{"id": None, "label": k, "category": None, "total": per[k], "cells": {str(b): v for b, v in m[k].items()}} for k in keys],
        "categories": [],
        "note": "Anteil = Artikel, die den Namen nennen, je Artikel der Bubble. Vergleich mit dem Durchschnitt aller Bubbles "
                "(jede Bubble zählt gleich). Namen automatisch erkannt; Kurzformen wie „Siegmund“ sind dem vollen Namen zugeordnet.",
    }


async def actor(s, name: str, days: int = 30, limit: int = 12) -> dict:
    """Für die Akteursseite: Netzwerk der Ko-Nennungen und Sichtbarkeit je Bubble relativ zu deren Gesamtumfang."""
    params = {"n": name, "since": _since(days)}
    base = ("from articles a join sources src on src.id = a.source_id "
            "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate'")
    totals = collections.Counter(dict((await s.execute(text(f"select src.bubble_id, count(*) {base} group by 1"), {"since": params["since"]})).all()))
    # gleiche Trefferregel wie das Akteursprofil: erkannte Entität oder Wortfolge in Titel/Vorspann
    hits = (await s.execute(text(
        f"select src.bubble_id, a.entities {base} and (:n = any(a.entities) or a.tsv @@ phraseto_tsquery('simple', :n))"), params)).all()
    by_b = collections.Counter(b for b, _ in hits)
    m = index_matrix({(name, b): n for b, n in by_b.items()}, dict(totals), [name])[name] if hits else {}
    bubbles = await _bubbles(s)
    vis = [{
        "bubble_id": b["id"], "name": b["name"], "color": b["color"], "n": by_b.get(b["id"], 0), "total": totals.get(b["id"], 0),
        "per_1000": round(1000 * by_b.get(b["id"], 0) / totals[b["id"]], 1) if totals.get(b["id"]) else 0.0,
        "index": round(m[b["id"]]["index"], 2) if b["id"] in m else None,
    } for b in bubbles]
    return {"name": name, "days": days, "mentions": len(hits), "visibility": vis,
            "network": cooccurrence([ents or [] for _, ents in hits], name, limit)}
