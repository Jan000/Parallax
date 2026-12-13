"""Gesamtnetz aller Akteure (Einblicke → Netzwerk): alle vereinheitlichten Namen eines Zeitraums und ihre
überzufälligen Ko-Nennungen. Kostenlos (kein LLM), stündlich vorberechnet (Job `build_networks`), weil die
Berechnung über Zehntausende Artikel und das Layout einige Sekunden brauchen.

Knoten: Normalform aus dem Namensregister (Bruchstücke/Rollen/Mediennamen entfallen), ≥ MIN_MENTIONS Artikel.
Kanten: gemeinsame Nennung im selben Artikel, nur überzufällige (≥ MIN_SHARED, z ≥ MIN_Z_GLOBAL).
Layout: die LAYOUT_TOP häufigsten Namen per Kräfte-Layout; alle übrigen neben ihre stärksten Nachbarn
(sie erscheinen in der App erst beim Hineinzoomen). Gruppen per Louvain über das ganze Netz.
"""
from __future__ import annotations

import collections
import logging
import math
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.insights.attention import (MIN_SHARED, _layout, _source_names, canonical_names, communities, edge_stats,
                                    index_matrix, is_clean_name)

log = logging.getLogger(__name__)

MIN_MENTIONS = 3
MIN_Z_GLOBAL = 4.0     # strenger als im Akteursnetz: über das ganze Korpus gibt es viel mehr Paare
MAX_NODES = 25_000
MAX_EDGES = 60_000
LAYOUT_TOP = 1500
FOCUS_INDEX = 1.6      # ab diesem Vielfachen des Bubble-Durchschnitts gilt eine Bubble als Schwerpunkt
DAYS = (7, 30)


def cache_key(days: int) -> str:
    return f"net|{days}"


async def _registry(s) -> dict[str, tuple[str, str | None]]:
    from app.insights.entities import kind_of

    rows = (await s.execute(text("select name, canonical, kind, ner_label from entity_names"))).all()
    return {n: (c or n, kind_of(l, k)) for n, c, k, l in rows}


def genitive_aliases(freq: collections.Counter, known: dict[str, str]) -> dict[str, str]:
    """Genitiv auch bei seltenen Namen: „Wadephuls“ → „Wadephul“, oder – wenn es die Kurzform nicht für sich gibt –
    → der eindeutige volle Name mit diesem Nachnamen („Johann Wadephul“; der häufigste, wenn er ≥ 3× so oft ist)."""
    by_last: dict[str, list[str]] = collections.defaultdict(list)
    for n in freq:
        if " " in n:
            by_last[n.rsplit(" ", 1)[1]].append(n)
    out = {}
    for n in freq:
        if n in known or " " in n or not n.endswith("s") or len(n) < 5:
            continue
        base = n[:-1]
        if base in freq:
            out[n] = base
        elif full := sorted(by_last.get(base, []), key=lambda m: -freq[m]):
            if len(full) == 1 or freq[full[0]] >= 3 * freq[full[1]]:
                out[n] = full[0]
    return out


def _place_tail(order: list[str], laid: dict[str, tuple[float, float]], nbrs: dict[str, list[tuple[str, float]]],
                group: dict[str, int], seed: int = 3) -> dict[str, tuple[float, float]]:
    """Namen ohne eigenes Layout neben ihre stärksten bereits platzierten Nachbarn setzen (sonst an den Rand ihrer
    Gruppe bzw. außen herum). Reihenfolge = Häufigkeit, damit auch Ketten seltener Namen Anschluss finden."""
    rnd = random.Random(seed)
    pos = dict(laid)
    cent: dict[int, list[tuple[float, float]]] = collections.defaultdict(list)
    for n, xy in laid.items():
        cent[group.get(n, -1)].append(xy)
    centroid = {g: (sum(x for x, _ in v) / len(v), sum(y for _, y in v) / len(v)) for g, v in cent.items() if v}
    for n in order:
        if n in pos:
            continue
        near = [(pos[m], w) for m, w in nbrs.get(n, []) if m in pos][:5]
        r = 0.015 + 0.02 * rnd.random()
        a = rnd.random() * 2 * math.pi
        if near:
            tw = sum(w for _, w in near)
            x = sum(p[0] * w for p, w in near) / tw
            y = sum(p[1] * w for p, w in near) / tw
        elif group.get(n, -1) in centroid:
            x, y = centroid[group[n]]
            r = 0.05 + 0.05 * rnd.random()
        else:
            x, y, r = 0.0, 0.0, 1.05 + 0.15 * rnd.random()
        pos[n] = (round(x + r * math.cos(a), 4), round(y + r * math.sin(a), 4))
    return pos


async def build(s, days: int) -> dict:
    since = datetime.now(UTC) - timedelta(days=days)
    reg = await _registry(s)
    from app.insights.entities import HIDDEN

    media = await _source_names(s)
    q = text("select src.bubble_id, a.entities from articles a join sources src on src.id = a.source_id "
             "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate'")
    surf: dict[str, str | None] = {}

    def canon(e: str) -> str | None:
        if e in surf:
            return surf[e]
        c, k = reg.get(e, (e, None))
        ok = is_clean_name(e) and k not in HIDDEN and e.lower().removesuffix(".de") not in media and c.lower() not in media
        surf[e] = c if ok else None
        return surf[e]

    # Durchgang 1: Häufigkeit je Normalform (und je Bubble)
    docs: list[tuple[int, list[str]]] = []
    freq = collections.Counter()
    for bid, ents in (await s.execute(q, {"since": since})).all():
        names = {c for e in (ents or []) if (c := canon(e))}
        if names:
            docs.append((bid, list(names)))
            freq.update(names)
    alias = canonical_names(freq, top=2000)
    alias.update(genitive_aliases(freq, alias))

    def resolve(n: str) -> str:
        for _ in range(3):  # Ketten auflösen
            if n not in alias or alias[n] == n:
                break
            n = alias[n]
        return n

    docs = [(b, list({resolve(n) for n in names})) for b, names in docs]
    freq = collections.Counter(n for _, names in docs for n in names)
    nodes = [n for n, c in freq.most_common(MAX_NODES) if c >= MIN_MENTIONS]
    idx = {n: i for i, n in enumerate(nodes)}
    # Durchgang 2: Paare unter den Knoten, Bubble-Zähler
    # Paare als Ganzzahl-Codes i·N+j sammeln und mit numpy zählen (ein Dict mit Millionen Tupeln bräuchte Hunderte MB)
    import numpy as np

    by_bubble = collections.Counter()
    totals = collections.Counter()
    nn = len(nodes)
    buf: list[int] = []
    parts = []
    for bid, names in docs:
        totals[bid] += 1
        ids = sorted(idx[n] for n in names if n in idx)
        for i in ids:
            by_bubble[(nodes[i], bid)] += 1
        for x in range(len(ids)):
            for y in range(x + 1, len(ids)):
                buf.append(ids[x] * nn + ids[y])
        if len(buf) > 2_000_000:
            parts.append(np.asarray(buf, dtype=np.int64)); buf = []
    parts.append(np.asarray(buf, dtype=np.int64))
    codes, counts = np.unique(np.concatenate(parts), return_counts=True)
    del parts, buf
    n_docs = len(docs)
    edges = []
    for code, w in zip(codes[counts >= MIN_SHARED].tolist(), counts[counts >= MIN_SHARED].tolist()):
        i, j = divmod(code, nn)
        st, lift, z = edge_stats(w, freq[nodes[i]], freq[nodes[j]], n_docs)
        if z >= MIN_Z_GLOBAL:
            edges.append((i, j, w, st, lift))
    del codes, counts
    edges.sort(key=lambda e: -e[3])
    edges = edges[:MAX_EDGES]

    group = communities(nodes, [(nodes[i], nodes[j], st) for i, j, _w, st, _l in edges])
    # Layout: häufigste Namen per Kräfte-Layout (Dummy-Mitte ohne Kanten an Index 0), Rest daneben
    top = nodes[:LAYOUT_TOP]
    top_i = {n: k + 1 for k, n in enumerate(top)}
    lay_edges = [(top_i[nodes[i]], top_i[nodes[j]], st) for i, j, _w, st, _l in edges if nodes[i] in top_i and nodes[j] in top_i]
    xy = _layout(len(top) + 1, lay_edges, [0.0] + [float(freq[n]) for n in top], iters=200)
    laid = {n: xy[top_i[n]] for n in top}
    nbrs: dict[str, list[tuple[str, float]]] = collections.defaultdict(list)
    for i, j, _w, st, _l in edges:
        nbrs[nodes[i]].append((nodes[j], st))
        nbrs[nodes[j]].append((nodes[i], st))
    for v in nbrs.values():
        v.sort(key=lambda t: -t[1])
    pos = _place_tail(nodes, laid, nbrs, group)

    # Bubble-Profil je Name und Schwerpunkt (Bubble mit deutlich überdurchschnittlichem Anteil)
    bubbles = [r[0] for r in (await s.execute(text("select id from bubbles order by sort"))).all()]
    m = index_matrix(dict(by_bubble), dict(totals), nodes)
    kinds: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for e, c in surf.items():
        if c:
            k = reg.get(e, (e, None))[1]
            if k:
                kinds[resolve(c)][k] += 1
    out_nodes = []
    for r, n in enumerate(nodes):
        cells = m.get(n, {})
        best = max(cells.items(), key=lambda kv: kv[1]["index"], default=(None, {"index": 0}))
        k = (reg.get(n, (n, None))[1]) or (kinds[n].most_common(1)[0][0] if kinds[n] else None)
        out_nodes.append({
            "name": n, "count": freq[n], "rank": r + 1, "kind": k, "community": group.get(n, -1),
            "x": pos[n][0], "y": pos[n][1],
            "focus": best[0] if best[1]["index"] >= FOCUS_INDEX and cells.get(best[0], {}).get("n", 0) >= 3 else None,
            "b": [by_bubble.get((n, b), 0) for b in bubbles],
        })
    return {
        "days": days, "built_at": datetime.now(UTC).isoformat(timespec="seconds"), "articles": n_docs,
        "bubble_ids": bubbles, "bubble_totals": [totals.get(b, 0) for b in bubbles], "nodes": out_nodes,
        # kompakt: [i, j, gemeinsame Artikel, Stärke ‰, Lift ×10]
        "edges": [[i, j, w, round(st * 1000), round(l * 10)] for i, j, w, st, l in edges],
        "groups": len({g for g in group.values() if g >= 0}), "laid_out": len(top),
    }


async def rebuild(days_list=DAYS) -> None:
    from app.db.models import ActorProfile
    from app.db.session import SessionLocal

    for days in days_list:
        async with SessionLocal() as s:
            t0 = datetime.now(UTC)
            data = await build(s, days)

            row = await s.get(ActorProfile, cache_key(days))
            if row:
                row.data, row.built_at = data, datetime.now(UTC)
            else:
                s.add(ActorProfile(key=cache_key(days), data=data))
            await s.commit()
            log.info("global network %sd: %s Namen, %s Kanten in %.1fs", days, len(data["nodes"]), len(data["edges"]),
                     (datetime.now(UTC) - t0).total_seconds())
