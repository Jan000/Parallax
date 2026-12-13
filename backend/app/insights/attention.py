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
            "Zeit", "Mann", "Frau", "German", "Germany", "Landes", "Bundes", "Sorge", "Kritik", "News", "Kinder", "Opposition", "Koalition", "Fraktion", "Ministerium", "Gericht", "Bürger", "Politik"}
_PARTICLES = {"von", "van", "de", "der", "den", "da", "di", "du", "le", "la", "al", "bin", "zu", "und", "of"}


def is_clean_name(e: str) -> bool:
    """Erkannter Name ohne Satzbruchstücke: großer Anfang, kleingeschriebene Wörter nur als Namenspartikel."""
    if len(e) <= 2 or not e[:1].isupper() or e in _GENERIC or any(ch in e for ch in "!?:;|/"):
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


def _layout(n: int, edges: list[tuple[int, int, float]], importance: list[float], iters: int = 300, seed: int = 7) -> list[tuple[float, float]]:
    """Kräftebasiertes Layout (Fruchterman-Reingold, gewichtet). Index 0 = Zentrum, fest im Ursprung.

    Anziehung entlang der Kanten ∝ Stärke, Abstoßung zwischen allen Knoten, leichte Schwerkraft je Wichtigkeit
    (häufig Mitgenannte liegen näher an der Mitte). Deterministisch (fester Startwert). Ergebnis in [-1, 1].
    """
    import numpy as np

    if n <= 1:
        return [(0.0, 0.0)] * n
    rng = np.random.default_rng(seed)
    imp = np.asarray(importance, dtype=float)
    rank = np.argsort(np.argsort(-imp[1:])) + 1
    ang = rank * 2.399963 + rng.uniform(-0.2, 0.2, n - 1)  # Goldener Winkel: gleichmäßige Startverteilung
    rad = 0.2 + 0.8 * np.sqrt((rank * 0.618034) % 1.0)  # Startradius unabhängig von der Wichtigkeit
    pos = np.zeros((n, 2))
    pos[1:, 0], pos[1:, 1] = rad * np.cos(ang), rad * np.sin(ang)
    k = 1.0 / np.sqrt(n)
    src = np.array([e[0] for e in edges], dtype=int)
    dst = np.array([e[1] for e in edges], dtype=int)
    w = np.array([e[2] for e in edges], dtype=float)
    w = w / (w.max() or 1.0)
    # schwache, gleichmäßige Schwerkraft: hält Teilnetze zusammen, ohne die Wichtigen in der Mitte zu ballen
    grav = np.full(n, 0.06)
    size_f = 1.0 + 2.0 * np.sqrt(imp / (imp[1:].max() or 1.0))
    size_f[0] = 1.0
    w = np.sqrt(w)  # Stärke gedämpft: sehr starke Paare ziehen nicht alles zusammen
    temp = 0.12
    for _ in range(iters):
        delta = pos[:, None, :] - pos[None, :, :]
        dist = np.linalg.norm(delta, axis=2) + 1e-6
        # Abstoßung, für wichtige (groß gezeichnete) Knoten stärker – sonst ballt sich der eng verknüpfte Kern
        disp = (delta / dist[..., None] * (k * k * size_f[:, None] * size_f[None, :] / dist)[..., None]).sum(axis=1)
        if len(w):
            d = pos[src] - pos[dst]
            dl = np.linalg.norm(d, axis=1) + 1e-6
            f = (d / dl[:, None]) * (dl * dl / k * w)[:, None]  # Anziehung ∝ Stärke
            np.add.at(disp, src, -f)
            np.add.at(disp, dst, f)
        disp -= pos * grav[:, None] * np.linalg.norm(pos, axis=1, keepdims=True) / k  # Schwerkraft zur Mitte
        length = np.linalg.norm(disp, axis=1, keepdims=True) + 1e-9
        pos += disp / length * np.minimum(length, temp)
        pos[0] = 0.0
        temp *= 0.985
    pos[1:] -= pos[1:].mean(axis=0)  # Netz um die Mitte zentrieren
    # Abstände zur Mitte gleichmäßig verteilen (Rang des Radius → √-Skala, Winkel bleiben): Der dicht verknüpfte
    # Kern nimmt so genug Fläche ein, statt als Knäuel an der Mitte zu kleben; Reihenfolge und Nachbarschaft bleiben.
    r = np.linalg.norm(pos[1:], axis=1) + 1e-9
    rr = np.argsort(np.argsort(r)) + 1
    target = 0.18 + 0.82 * np.sqrt(rr / (n - 1))
    pos[1:] = pos[1:] / r[:, None] * target[:, None]
    # Überlappungen auflösen: Mindestabstand je Paar ∝ gezeichnete Größe (wichtige Knoten brauchen mehr Platz).
    # Die Mitte (Index 0) bleibt fest und hält ebenfalls Abstand.
    need = 0.055 * (size_f[:, None] + size_f[None, :])
    need[0, :] = need[:, 0] = 0.06 * (2.5 + size_f)
    np.fill_diagonal(need, 0.0)
    for _ in range(120):
        delta = pos[:, None, :] - pos[None, :, :]
        dist = np.linalg.norm(delta, axis=2) + 1e-9
        over = np.clip(need - dist, 0.0, None)
        np.fill_diagonal(over, 0.0)
        if over.max() < 1e-4:
            break
        push = (delta / dist[..., None] * (over / 2)[..., None]).sum(axis=1)
        push[0] = 0.0
        pos += push
    m = np.abs(pos).max() or 1.0
    return [(round(float(x / m), 4), round(float(y / m), 4)) for x, y in pos]


MIN_SHARED = 3      # mindestens so viele gemeinsame Artikel für eine Verbindung
MIN_Z = 3.0         # und so viele Standardabweichungen über dem Zufallserwartungswert
MAX_EDGES = 2500    # Obergrenze für die Übertragung (stärkste zuerst)


def edge_stats(w: int, fa: int, fb: int, n: int) -> tuple[float, float, float]:
    """Stärke (gemeinsam/√(A·B)), Lift (beobachtet/erwartet) und z-Wert gegenüber dem Zufall.

    Erwartet = A·B/N, wenn beide Namen unabhängig voneinander in den N Artikeln vorkämen. z ≈ (w − e)/√e
    (Poisson-Näherung). So zählen nur Paare, die wirklich zusammengehören – nicht solche, die bloß beide häufig sind.
    """
    e = fa * fb / max(n, 1)
    return w / ((fa * fb) ** 0.5), (w / e if e > 0 else 0.0), ((w - e) / (e ** 0.5) if e > 0 else 0.0)


_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„\"'(])|\n+")


def sentences(text_: str) -> list[str]:
    """Grobe Satztrennung (reicht für Ko-Nennungen; Abkürzungen wie „z. B.“ teilen höchstens einen Satz zu viel)."""
    return [x.strip() for x in _SENT_SPLIT.split(text_ or "") if len(x.strip()) > 15]


def communities(nodes: list[str], edges: list[tuple[str, str, float]], seed: int = 1) -> dict[str, int]:
    """Gruppen eng verknüpfter Namen (Louvain, deterministisch). Gruppe 0 = größte; Einzelne ohne Gruppe → -1."""
    import networkx as nx

    g = nx.Graph()
    g.add_nodes_from(nodes)
    g.add_weighted_edges_from(edges, weight="w")
    if g.number_of_edges() == 0:
        return {n: -1 for n in nodes}
    parts = nx.community.louvain_communities(g, weight="w", seed=seed)
    order = sorted((sorted(p) for p in parts if len(p) > 1), key=lambda p: (-len(p), p[0]))
    out = {n: -1 for n in nodes}
    for i, p in enumerate(order):
        for n in p:
            out[n] = i
    return out


def cooccurrence(entity_lists: list[list[str]], center: str, limit: int = 12, per_node: int | None = None, layout: bool = False,
                 exclude: set[str] | None = None, registry: dict[str, tuple[str, str | None]] | None = None,
                 texts: list[str] | None = None, examples: int = 0, article_ids: list[int] | None = None) -> dict:
    """Netzwerk der Ko-Nennungen um [center].

    entity_lists = Entitäten je Artikel, in dem [center] vorkommt. Knoten = häufigste Mitgenannte (Rang 1 = am
    häufigsten, gezählt je Artikel). Namen werden über das Register ([registry]: Schreibweise → (Normalform, Art))
    vereinheitlicht; Bruchstücke und Rollenbezeichnungen (Art noise/role) entfallen.

    Verbindungen: mit [texts] (Text je Artikel) zählt die Nennung **im selben Satz** – genauer als „irgendwo im
    selben Artikel“; ohne Texte je Artikel. Keine feste Zahl je Knoten: Eine Kante bleibt, wenn sie statistisch
    auffällig ist (≥ MIN_SHARED gemeinsame Sätze bzw. Artikel, z ≥ MIN_Z über dem Zufall). Stärke =
    gemeinsam/√(A·B). [examples] > 0 sammelt je Kante Beispielsätze (für die KI-Beschreibung der Beziehung).
    """
    from app.insights.entities import HIDDEN

    ex = {x.lower() for x in (exclude or ())}
    reg = registry or {}

    def other(e: str) -> bool:
        return e != center and e not in center and center not in e

    def mapped(e: str) -> str | None:
        canon, kind = reg.get(e, (e, None))
        return None if kind in HIDDEN else canon

    # Mediennamen („WELT“, „WELT.de“) sind Absender, keine Akteure
    raw = [{e for e in ents if is_clean_name(e) and e.lower().removesuffix(".de") not in ex} for ents in entity_lists]
    surf2 = {}
    for st in raw:
        for e in st:
            if e not in surf2:
                surf2[e] = mapped(e)
    sets = [{surf2[e] for e in st if surf2[e]} for st in raw]
    freq = collections.Counter(e for st in sets for e in st)
    alias = canonical_names(freq)
    surf2 = {k: (alias.get(v, v) if v else None) for k, v in surf2.items()}
    # erst vereinheitlichen, dann das Zentrum samt Varianten (Kurzform, Genitiv) entfernen
    sets = [{alias.get(e, e) for e in st} for st in sets]
    sets = [{e for e in st if other(e)} for st in sets]
    freq = collections.Counter(e for st in sets for e in st)
    nodes = [e for e, c in freq.most_common(limit) if c >= 2 or limit <= 12]
    idx = set(nodes)

    # Einheiten für Verbindungen: Sätze (mit Texten) oder Artikel
    pair = collections.Counter()
    unit_freq = collections.Counter()
    ex_sent: dict[tuple[str, str], list[tuple[int, str]]] = collections.defaultdict(list)
    n_units = 0
    if texts is not None:
        surfaces = sorted((k for k, v in surf2.items() if v in idx), key=len, reverse=True)
        pattern = re.compile(r"(?<!\w)(" + "|".join(re.escape(x) for x in surfaces) + r")(?!\w)") if surfaces else None
        for ai, txt in enumerate(texts):
            if pattern is None:
                break
            for sent in sentences(txt):
                found = {surf2[m.group(1)] for m in pattern.finditer(sent)} & idx
                if not found:
                    continue
                n_units += 1
                unit_freq.update(found)
                inter = sorted(found)
                for i, a in enumerate(inter):
                    for b in inter[i + 1:]:
                        pair[(a, b)] += 1
                        if examples and len(ex_sent[(a, b)]) < examples and len(sent) <= 400:
                            ex_sent[(a, b)].append((ai, sent))
    else:
        for st in sets:
            inter = sorted(st & idx)
            if not inter:
                continue
            n_units += 1
            unit_freq.update(inter)
            for i, a in enumerate(inter):
                for b in inter[i + 1:]:
                    pair[(a, b)] += 1
    cand = {}
    for (a, b), w in pair.items():
        if w < MIN_SHARED:
            continue
        st, lift, z = edge_stats(w, unit_freq[a], unit_freq[b], n_units)
        if z >= MIN_Z:
            cand[(a, b)] = (w, st, lift, z)
    keep = set(sorted(cand, key=lambda k: -cand[k][1])[:MAX_EDGES])
    if per_node:
        by_node = collections.defaultdict(list)
        for key in keep:
            by_node[key[0]].append((cand[key][1], key))
            by_node[key[1]].append((cand[key][1], key))
        keep = {key for lst in by_node.values() for _st, key in sorted(lst, reverse=True)[:per_node]}
    total = max(len(entity_lists), 1)
    edges = [{"a": center, "b": n, "weight": freq[n], "strength": round(freq[n] / total, 4)} for n in nodes]
    edges += [{"a": a, "b": b, "weight": cand[(a, b)][0], "strength": round(cand[(a, b)][1], 4),
               "lift": round(cand[(a, b)][2], 2), "z": round(cand[(a, b)][3], 1)} for (a, b) in sorted(keep)]

    # Art je Knoten: Register (Normalform selbst oder häufigste Art ihrer Schreibweisen), sonst Heuristik
    kinds: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for surf, node in surf2.items():
        if node in idx and surf in reg and reg[surf][1]:
            kinds[node][reg[surf][1]] += 1
    def kind(n: str) -> str | None:
        if n in reg and reg[n][1]:
            return reg[n][1]
        return kinds[n].most_common(1)[0][0] if kinds[n] else ("person" if is_person_like(n) else None)
    group = communities(nodes, [(a, b, cand[(a, b)][1]) for (a, b) in keep])
    out_nodes = [{"name": n, "count": freq[n], "rank": i + 1, "kind": kind(n), "person": (kind(n) == "person"),
                  "community": group.get(n, -1)} for i, n in enumerate(nodes)]
    result = {"center": center, "articles": len(entity_lists), "nodes": out_nodes, "edges": edges,
              "unit": "sentence" if texts is not None else "article", "units": n_units,
              "groups": len({g for g in group.values() if g >= 0})}
    if examples:
        ids = article_ids or list(range(len(entity_lists)))
        result["examples"] = {f"{a}\u241f{b}": [(ids[i], snt) for i, snt in ex_sent[(a, b)]] for (a, b) in keep}
    if layout:
        order = [center] + nodes
        pos_i = {n: i for i, n in enumerate(order)}
        # Kanten zur Mitte zählen fürs Layout nicht: Sie verbinden alles mit allem und würden die wichtigsten
        # Namen um das Zentrum ballen. So liegen Namen beieinander, die untereinander oft gemeinsam vorkommen.
        xy = _layout(len(order), [(pos_i[e["a"]], pos_i[e["b"]], e["strength"]) for e in edges if e["a"] != center],
                     [float(total)] + [float(freq[n]) for n in nodes])
        result["center_xy"] = list(xy[0])
        for nd, (x, y) in zip(out_nodes, xy[1:]):
            nd["x"], nd["y"] = x, y
    return result


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


async def _source_names(s) -> set[str]:
    rows = (await s.execute(text("select name from sources"))).scalars().all()
    out = set()
    for n in rows:
        base = re.sub(r"\s*\(.*?\)\s*", "", n).strip()  # „FAZ (YouTube)“ → „FAZ“
        out.update({n.lower(), base.lower(), base.lower().removesuffix(".de"), base.lower().removesuffix(" online")})
    return out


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
    from app.insights.entities import HIDDEN, load_map

    totals = collections.Counter(b for b, _ in rows)
    freq = collections.Counter(e for _, ents in rows for e in set(ents or []) if is_clean_name(e))
    # Register: Normalform und Art für die häufigsten Schreibweisen (Bruchstücke/Rollen raus)
    reg = await load_map(s, [e for e, _ in freq.most_common(3000)])
    surf = {}
    for e in freq:
        canon, kind = reg.get(e, (e, None))
        surf[e] = None if kind in HIDDEN else (canon, kind)
    alias = canonical_names(collections.Counter({v[0]: freq[k] for k, v in surf.items() if v}))
    counts = collections.Counter()
    per = collections.Counter()
    kind_of = {}
    for bid, ents in rows:
        seen = set()
        for e in set(ents or []):
            m_ = surf.get(e)
            if not m_:
                continue
            name_ = alias.get(m_[0], m_[0])
            if m_[1]:
                kind_of.setdefault(name_, m_[1])
            seen.add(name_)
        for e in seen:
            k = kind_of.get(e)
            if persons_only and not (k == "person" or (k is None and is_person_like(e))):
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
                "(jede Bubble zählt gleich). Namen automatisch erkannt und vereinheitlicht (Kurzformen, Schreibvarianten).",
    }


async def actor(s, name: str, days: int = 30, limit: int = 12, examples: int = 0) -> dict:
    """Für die Akteursseite: Netzwerk der Ko-Nennungen und Sichtbarkeit je Bubble relativ zu deren Gesamtumfang."""
    params = {"n": name, "since": _since(days)}
    base = ("from articles a join sources src on src.id = a.source_id "
            "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate'")
    totals = collections.Counter(dict((await s.execute(text(f"select src.bubble_id, count(*) {base} group by 1"), {"since": params["since"]})).all()))
    # gleiche Trefferregel wie das Akteursprofil: erkannte Entität oder Wortfolge in Titel/Vorspann
    hits = (await s.execute(text(
        f"select src.bubble_id, a.entities, a.id, concat_ws(E'\\n', a.title, a.lead, left(a.body_text, 4000)) "
        f"{base} and (:n = any(a.entities) or a.tsv @@ phraseto_tsquery('simple', :n))"), params)).all()
    by_b = collections.Counter(h[0] for h in hits)
    m = index_matrix({(name, b): n for b, n in by_b.items()}, dict(totals), [name])[name] if hits else {}
    bubbles = await _bubbles(s)
    vis = [{
        "bubble_id": b["id"], "name": b["name"], "color": b["color"], "n": by_b.get(b["id"], 0), "total": totals.get(b["id"], 0),
        "per_1000": round(1000 * by_b.get(b["id"], 0) / totals[b["id"]], 1) if totals.get(b["id"]) else 0.0,
        "index": round(m[b["id"]]["index"], 2) if b["id"] in m else None,
    } for b in bubbles]
    return {"name": name, "days": days, "mentions": len(hits), "visibility": vis,
            "network": await actor_network(s, name, hits, limit, examples)}


async def actor_network(s, name: str, hits: list, limit: int, examples: int = 0) -> dict:
    from app.insights.entities import load_map

    reg = await load_map(s, list({e for h in hits for e in (h[1] or [])}))
    return cooccurrence([h[1] or [] for h in hits], name, limit, layout=True, exclude=await _source_names(s), registry=reg,
                        texts=[h[3] or "" for h in hits], examples=examples, article_ids=[h[2] for h in hits])
