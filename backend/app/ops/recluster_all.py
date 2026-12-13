"""Alle geclusterten Artikel mit der aktuellen Zuordnungsregel (clusterer.choose_story) neu Storys zuordnen.

Nachgespielt wird in Zeitreihenfolge wie im laufenden Betrieb: Kandidaten sind die 40 ähnlichsten früheren Artikel
innerhalb des Cluster-Fensters, Überschriften-Treffer über Trigramme (wie pg_trgm). Danach:
- Jede neue Story übernimmt die alte Story-ID mit der größten Artikel-Überschneidung (bei Gleichstand bevorzugt mit
  Analyse/Lesezeichen) → Analysen, Lesezeichen, Dachthema, Briefing-/Projekt-Verweise bleiben gültig.
- Nicht übernommene alte Storys werden „merged“ und verweisen auf die Story mit den meisten ihrer Artikel
  (die API leitet weiter), Lesezeichen wandern mit. Story-Zeilen werden nie gelöscht.
- Neue Storys erben Dachthema/Kategorie der alten Story mit der größten Überschneidung.
Die Cluster-Sperre (LOCK_ID) wird für den ganzen Lauf gehalten.

Aufruf: sudo docker compose exec -T worker python -m app.ops.recluster_all [--dry-run]
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import text

from app.cluster.clusterer import LOCK_ID, Candidate, choose_story, refresh_story, title_match
from app.core.config import get_settings
from app.db.models import Story
from app.db.session import SessionLocal

log = logging.getLogger(__name__)
K = 40


def _trigrams(s: str | None) -> set[str]:
    out: set[str] = set()
    for w in re.findall(r"\w+", (s or "").lower()):
        w = f"  {w} "
        out.update(w[x:x + 3] for x in range(len(w) - 2))
    return out


def replay(ids, E, ts, src, tkeys) -> np.ndarray:
    """Zuordnung nachspielen → Cluster-Nummer je Artikel (Reihenfolge wie übergeben, zeitlich sortiert)."""
    n = len(ids)
    win = get_settings().cluster_window_hours * 3600
    tri = [_trigrams(k) for k in tkeys]
    assign = np.full(n, -1, np.int64)
    size: list[int] = []
    first: list[float] = []
    for b0 in range(0, n, 500):
        b1 = min(n, b0 + 500)
        lo = int(np.searchsorted(ts, ts[b0] - win))
        S = E[b0:b1] @ E[lo:b1].T
        for r in range(b1 - b0):
            i = b0 + r
            start = int(np.searchsorted(ts, ts[i] - win)) - lo
            row = S[r, start:i - lo]
            cands: dict[int, Candidate] = {}
            if row.size:
                k = min(K, row.size)
                top = np.argpartition(-row, k - 1)[:k]
                t_i = datetime.fromtimestamp(ts[i], UTC)
                for x in top:
                    j = int(x) + start + lo
                    c = assign[j]
                    cand = cands.get(c)
                    if cand is None:
                        cand = cands[c] = Candidate(int(c), [], size[c], datetime.fromtimestamp(first[c], UTC))
                    sim = float(row[x])
                    cand.sims.append(sim)
                    if not cand.title_hit and src[i] != src[j] and abs(ts[i] - ts[j]) <= 36 * 3600 and tri[i] and tri[j]:
                        tsim = len(tri[i] & tri[j]) / len(tri[i] | tri[j])
                        cand.title_hit = title_match(tsim, sim, tkeys[i], tkeys[j])
                best = choose_story(list(cands.values()), t_i)
            else:
                best = None
            if best is None:
                best = len(size)
                size.append(0)
                first.append(float(ts[i]))
            assign[i] = best
            size[best] += 1
    return assign


async def recluster_all(dry_run: bool = False) -> dict:
    t0 = time.time()
    async with SessionLocal() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_ID})
        rows = (await s.execute(text(
            """SELECT a.id, a.story_id, a.source_id, a.title_key, a.embedding::text AS emb,
                      extract(epoch FROM coalesce(a.published_at, a.fetched_at)) AS ts
               FROM articles a WHERE a.state = 'clustered' AND a.embedding IS NOT NULL
               ORDER BY coalesce(a.published_at, a.fetched_at), a.id"""))).all()
        ids = np.array([r.id for r in rows])
        old = np.array([r.story_id for r in rows])
        E = np.array([json.loads(r.emb) for r in rows], np.float32)
        ts = np.array([float(r.ts) for r in rows])
        assign = replay(ids, E, ts, [r.source_id for r in rows], [r.title_key for r in rows])
        log.info("nachgespielt: %d Artikel in %.0fs", len(rows), time.time() - t0)

        # alte IDs übernehmen (größte Überschneidung zuerst; Analysen/Lesezeichen bei Gleichstand bevorzugt)
        keep_pref = set((await s.scalars(text(
            "SELECT story_id FROM story_analyses UNION SELECT story_id FROM saved_stories"))).all())
        overlap = Counter(zip(assign.tolist(), old.tolist()))
        new_to_old: dict[int, int] = {}
        used: set[int] = set()
        for (c, o), cnt in sorted(overlap.items(), key=lambda kv: (-kv[1], kv[0][1] not in keep_pref)):
            if c not in new_to_old and o not in used and o is not None:
                new_to_old[c] = o
                used.add(o)
        clusters = sorted(set(assign.tolist()))
        old_stories = set(old.tolist())
        sizes = Counter(assign.tolist())
        stats = {
            "artikel": len(rows), "storys_vorher": len(old_stories), "storys_nachher": len(clusters),
            "ids_übernommen": len(new_to_old), "neue_storys": len(clusters) - len(new_to_old),
            "alte_storys_aufgelöst": len(old_stories - used),
            "davon_mit_analyse_oder_lesezeichen": len((old_stories - used) & keep_pref),
            "einzelartikel": sum(1 for v in sizes.values() if v == 1), "größte": max(sizes.values()),
            "größte_vorher": max(Counter(old.tolist()).values()),
        }
        if dry_run:
            return stats
        # Rückfallebene: alte Zuordnung und Story-Status sichern
        import os

        os.makedirs("/data/media/work", exist_ok=True)
        st_rows = (await s.execute(text("SELECT id, status, merged_into FROM stories WHERE id = ANY(:ids)"), {"ids": list(old_stories)})).all()
        json.dump({"articles": [[int(a), int(o)] for a, o in zip(ids.tolist(), old.tolist())],
                   "stories": [[r.id, r.status, r.merged_into] for r in st_rows]},
                  open(f"/data/media/work/recluster_backup_{int(time.time())}.json", "w"))

        # Dachthema/Kategorie für neue Storys: von der alten Story mit der größten Überschneidung
        best_old = {}
        for (c, o), cnt in sorted(overlap.items(), key=lambda kv: -kv[1]):
            best_old.setdefault(c, o)
        meta = {r.id: r for r in (await s.execute(text(
            "SELECT id, group_id, category FROM stories WHERE id = ANY(:ids)"), {"ids": list(old_stories)})).all()}
        final: dict[int, int] = {}
        for c in clusters:
            if c in new_to_old:
                final[c] = new_to_old[c]
            else:
                m = meta.get(best_old.get(c))
                st = Story(centroid=E[assign == c][0].tolist(), title="", top_entities=[], article_count=0, source_count=0,
                           group_id=m.group_id if m else None, category=m.category if m else None)
                s.add(st)
                await s.flush()
                final[c] = st.id
        sid = np.array([final[c] for c in assign.tolist()])
        await s.execute(text(
            "UPDATE articles a SET story_id = v.sid FROM (SELECT unnest(CAST(:ids AS bigint[])) AS id, unnest(CAST(:sids AS bigint[])) AS sid) v "
            "WHERE a.id = v.id AND a.story_id IS DISTINCT FROM v.sid"), {"ids": ids.tolist(), "sids": sid.tolist()})
        await s.execute(text("UPDATE stories SET status = 'active', merged_into = NULL WHERE id = ANY(:ids)"), {"ids": list(final.values())})
        # aufgelöste alte Storys → Verweis auf die Story mit den meisten ihrer Artikel, Lesezeichen mitnehmen
        dest: dict[int, Counter] = defaultdict(Counter)
        for o, f in zip(old.tolist(), sid.tolist()):
            dest[o][f] += 1
        for o in old_stories - used:
            target = dest[o].most_common(1)[0][0]
            await s.execute(text("UPDATE stories SET status = 'merged', merged_into = :t WHERE id = :o"), {"t": target, "o": o})
            await s.execute(text("INSERT INTO saved_stories (story_id, saved_at, note) SELECT :t, saved_at, note FROM saved_stories "
                                 "WHERE story_id = :o ON CONFLICT DO NOTHING"), {"t": target, "o": o})
            await s.execute(text("DELETE FROM saved_stories WHERE story_id = :o"), {"o": o})
            await s.execute(text("DELETE FROM story_bubble_coverage WHERE story_id = :o"), {"o": o})
        for k, f in enumerate(final.values()):
            await refresh_story(s, f)
            if k % 2000 == 0:
                log.info("Storys neu berechnet: %d/%d", k, len(final))
        await s.commit()
    from app.scoring.scorer import score_stories

    await score_stories(set(final.values()))
    stats["sekunden"] = round(time.time() - t0)
    return stats


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    print(asyncio.run(recluster_all(dry_run="--dry-run" in sys.argv)))
