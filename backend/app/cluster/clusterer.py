"""Inkrementelles Online-Clustering von Artikeln zu Storys.

Kandidatensuche über pgvector-kNN auf bereits geclusterten Artikeln im Zeitfenster.
Score je Kandidaten-Story = Mischung aus max. Artikel-Ähnlichkeit, Centroid-Ähnlichkeit und Entitäts-Überlappung.
Zusätzlich: Überschriften-Treffer (title_match) – wortgleiche Agenturmeldungen anderer Quellen erreichen im Embedding
oft nur 0,87–0,92 (unterschiedlich viel Volltext eingebettet) und blieben sonst getrennt (Auswertung 12/2026: 16 % der
Paare mit fast gleicher Überschrift lagen in verschiedenen Storys).
"""

import json
import re

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models import Article, Story
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

W_MAX, W_CENTROID, W_ENT = 0.55, 0.35, 0.10
# Clustern und Zusammenführen ändern dieselben Zeilen (articles/stories) → nacheinander statt Deadlock
LOCK_ID = 4_242_001
# Verkettung begrenzen: Eine Story nimmt nur innerhalb von FOLLOWUP_H nach ihrem Beginn bereitwillig neue Artikel auf.
# Danach steigt die nötige Ähnlichkeit je Tag um AGE_PENALTY – Folgeereignisse (nächster Spieltag, neue Wendung)
# werden eigene Storys und hängen über das Dachthema zusammen, statt eine Story über Wochen wachsen zu lassen.
FOLLOWUP_H, AGE_PENALTY = 48, 0.03
# Überschriften-Treffer: Trigramm-Ähnlichkeit der normalisierten Überschrift (articles.title_key, Migration 0036) plus
# Inhaltsähnlichkeit, andere Quelle, höchstens TITLE_WINDOW_H auseinander. Kurze/generische Überschriften und
# abweichende Zahlen („tagesschau 20:00 Uhr, 11.12.“ ↔ „12.12.“) zählen nicht.
TITLE_TRGM, TITLE_EMB = 0.60, 0.92
TITLE_TRGM_STRICT, TITLE_EMB_STRICT = 0.75, 0.90
TITLE_WINDOW_H, TITLE_MIN_LEN = 36, 25
_DIGITS = re.compile(r"\d+")


def title_match(tsim: float, esim: float, key_a: str, key_b: str) -> bool:
    if min(len(key_a or ""), len(key_b or "")) < TITLE_MIN_LEN:
        return False
    if set(_DIGITS.findall(key_a)) != set(_DIGITS.findall(key_b)):
        return False
    return (tsim >= TITLE_TRGM and esim >= TITLE_EMB) or (tsim >= TITLE_TRGM_STRICT and esim >= TITLE_EMB_STRICT)


def title_pair_ok(n_hits: int, n_a: int, n_b: int, csim: float) -> bool:
    """Zwei Storys wegen Überschriften-Treffern zusammenführen? Eine einzelne Agenturkopie in einer gemischten Story
    darf keine großen Storys verbinden: kleine Story (≤ 3) → mindestens die Hälfte ihrer Artikel trifft und
    Mittelpunkte ≥ 0,88; sonst ≥ 2 Treffer und Mittelpunkte ≥ 0,92."""
    small = min(n_a, n_b)
    if small <= 3:
        return n_hits >= max(1, small / 2) and csim >= 0.88
    return n_hits >= 2 and csim >= 0.92


TITLE_SQL = """
    SELECT x.id AS aid, y.story_id, x.title_key AS ka, y.title_key AS kb, similarity(x.title_key, y.title_key) AS tsim,
           1 - (x.embedding <=> y.embedding) AS esim, st.first_seen
    FROM articles x
    JOIN LATERAL (
      SELECT y.story_id, y.title_key, y.embedding FROM articles y
      WHERE y.title_key % x.title_key AND y.id <> x.id AND y.source_id <> x.source_id AND y.story_id IS NOT NULL
        AND coalesce(y.published_at, y.fetched_at) BETWEEN coalesce(x.published_at, x.fetched_at) - make_interval(hours => :w)
                                                       AND coalesce(x.published_at, x.fetched_at) + make_interval(hours => :w)
    ) y ON true
    JOIN stories st ON st.id = y.story_id AND st.status = 'active'
    WHERE length(x.title_key) >= :minlen AND {where}
"""


async def _title_hits(s, article_id: int) -> dict[int, datetime]:
    """Storys mit Überschriften-Treffer für einen Artikel → {story_id: first_seen}."""
    await s.execute(text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {"t": str(TITLE_TRGM)})
    rows = (await s.execute(text(TITLE_SQL.format(where="x.id = :aid")),
                            {"aid": article_id, "w": TITLE_WINDOW_H, "minlen": TITLE_MIN_LEN})).all()
    return {r.story_id: r.first_seen for r in rows if title_match(float(r.tsim), float(r.esim), r.ka, r.kb)}


@dataclass
class Candidate:
    story_id: int
    max_sim: float
    centroid_sim: float
    entities: list[str]
    first_seen: datetime | None = None


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = {x.lower() for x in a}, {x.lower() for x in b}
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def age_penalty(first_seen: datetime | None, ts: datetime) -> float:
    """Abzug für Storys, die schon länger als FOLLOWUP_H laufen (0 davor, danach AGE_PENALTY je Tag)."""
    if first_seen is None:
        return 0.0
    hours = (ts - first_seen).total_seconds() / 3600 - FOLLOWUP_H
    return AGE_PENALTY * hours / 24 if hours > 0 else 0.0


def combined_score(c: Candidate, entities: list[str], ts: datetime | None = None) -> float:
    base = W_MAX * c.max_sim + W_CENTROID * c.centroid_sim + W_ENT * min(1.0, 2 * jaccard(entities, c.entities))
    return base - (age_penalty(c.first_seen, ts) if ts is not None else 0.0)


async def _candidates(s, emb: list[float], ts: datetime, exclude_article: int) -> list[Candidate]:
    window = timedelta(hours=get_settings().cluster_window_hours)
    rows = (
        await s.execute(
            text(
                """
                WITH nn AS (
                  SELECT a.story_id, 1 - (a.embedding <=> CAST(:emb AS vector)) AS sim
                  FROM articles a
                  WHERE a.story_id IS NOT NULL AND a.id <> :aid
                    AND coalesce(a.published_at, a.fetched_at) BETWEEN :t0 AND :t1
                  ORDER BY a.embedding <=> CAST(:emb AS vector)
                  LIMIT 40
                )
                SELECT nn.story_id, max(nn.sim) AS max_sim,
                       1 - (st.centroid <=> CAST(:emb AS vector)) AS centroid_sim,
                       st.top_entities, st.first_seen
                FROM nn JOIN stories st ON st.id = nn.story_id AND st.status = 'active'
                GROUP BY nn.story_id, st.centroid, st.top_entities, st.first_seen
                """
            ),
            {"emb": str(emb), "aid": exclude_article, "t0": ts - window, "t1": ts + window},
        )
    ).all()
    return [Candidate(r.story_id, float(r.max_sim), float(r.centroid_sim), list(r.top_entities or []), r.first_seen) for r in rows]


async def refresh_story(s, story_id: int) -> None:
    """Aggregierte Felder einer Story aus ihren Artikeln neu berechnen."""
    arts = (
        await s.execute(
            select(Article.id, Article.title, Article.embedding, Article.entities, Article.source_id, Article.published_at, Article.fetched_at).where(
                Article.story_id == story_id
            )
        )
    ).all()
    st = await s.get(Story, story_id)
    if not arts:
        st.status = "archived"
        st.article_count = 0
        return
    embs = np.array([a.embedding for a in arts], dtype=np.float32)
    centroid = embs.mean(axis=0)
    centroid /= np.linalg.norm(centroid) or 1.0
    rep = int(np.argmax(embs @ centroid))  # repräsentativster Artikel
    ent_counts: Counter[str] = Counter()
    surface: dict[str, str] = {}
    for a in arts:
        for e in (a.entities or [])[:10]:
            ent_counts[e.lower()] += 1
            surface.setdefault(e.lower(), e)
    times = [a.published_at or a.fetched_at for a in arts]
    st.centroid = centroid.tolist()
    st.title = arts[rep].title
    st.top_entities = [surface[e] for e, n in ent_counts.most_common(10) if n >= 2 or len(arts) <= 2][:10]
    st.article_count = len(arts)
    st.source_count = len({a.source_id for a in arts})
    st.first_seen = min(times)
    st.last_updated = max(times)


async def cluster_pending(batch: int = 200) -> dict:
    threshold = get_settings().cluster_threshold
    assigned = created = 0
    async with SessionLocal() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_ID})
        # HNSW filtert erst nach der Nachbarsuche – iterativer Scan sorgt dafür, dass genug geclusterte Nachbarn übrig bleiben
        await s.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        await s.execute(text("SET LOCAL hnsw.ef_search = 100"))
        arts = (
            await s.scalars(
                select(Article)
                .where(Article.state == "enriched")
                .order_by(Article.published_at.nulls_last(), Article.id)
                .limit(batch)
                .with_for_update(skip_locked=True, of=Article)
            )
        ).unique().all()
        touched: set[int] = set()
        for a in arts:
            ts = a.published_at or a.fetched_at or datetime.now(UTC)
            cands = await _candidates(s, a.embedding, ts, a.id)
            titled = await _title_hits(s, a.id)
            best, best_score = None, 0.0
            for c in cands:
                sc = combined_score(c, a.entities or [], ts)
                if c.story_id in titled:  # Überschriften-Treffer reicht (Altersabzug gilt weiter)
                    sc = max(sc, threshold - age_penalty(c.first_seen, ts))
                if sc > best_score:
                    best, best_score = c.story_id, sc
            for sid, first_seen in titled.items():  # Treffer außerhalb der kNN-Kandidaten
                sc = threshold - age_penalty(first_seen, ts)
                if sc > best_score:
                    best, best_score = sid, sc
            if best and best_score >= threshold:
                a.story_id = best
                assigned += 1
            else:
                st = Story(centroid=a.embedding, title=a.title, top_entities=(a.entities or [])[:10], article_count=1, source_count=1, first_seen=ts, last_updated=ts)
                s.add(st)
                await s.flush()
                a.story_id = st.id
                created += 1
            a.state = "clustered"
            await s.flush()
            touched.add(a.story_id)
            # Centroid sofort aktualisieren, damit Folgeartikel im selben Batch korrekt matchen
            await refresh_story(s, a.story_id)
        await s.commit()
    if touched:
        from app.scoring.scorer import score_stories

        await score_stories(touched)
    return {"assigned": assigned, "new_stories": created}


async def merge_into(s, keep: int, drop: int) -> None:
    """Story `drop` in `keep` aufgehen lassen (Artikel, Lesezeichen und Themenzuordnung wandern mit)."""
    await s.execute(text("UPDATE articles SET story_id = :k WHERE story_id = :d"), {"k": keep, "d": drop})
    await s.execute(
        text(
            """UPDATE stories SET group_id = coalesce(group_id, (SELECT group_id FROM stories WHERE id = :d)),
                                 category = coalesce(category, (SELECT category FROM stories WHERE id = :d)) WHERE id = :k"""
        ),
        {"k": keep, "d": drop},
    )
    await s.execute(text("UPDATE stories SET status = 'merged', merged_into = :k WHERE id = :d"), {"k": keep, "d": drop})
    await s.execute(
        text("INSERT INTO saved_stories (story_id, saved_at, note) SELECT :k, saved_at, note FROM saved_stories WHERE story_id = :d ON CONFLICT DO NOTHING"),
        {"k": keep, "d": drop},
    )
    await s.execute(text("DELETE FROM saved_stories WHERE story_id = :d"), {"d": drop})


REL_CENTROID, REL_JACCARD, REL_MIN_ARTICLES, REL_SLACK = 0.975, 0.25, 4, 0.02
SAMPLE = 40  # Artikel je Story für Linkage/Kohärenz (die neuesten)


def merge_decision(link: float | None, csim: float, intra_keep: float | None, intra_drop: float | None,
                   n_keep: int, n_drop: int, jaccard: float, link_threshold: float = 0.912, gap_h: float = 0.0) -> bool:
    """Zusammenführen? Absolut: mittlere Artikel-Ähnlichkeit ≥ link_threshold.
    Relativ (große Storys): Die Paare zwischen den Storys sind so ähnlich wie die Artikel innerhalb jeder Story –
    große Storys erreichen den absoluten Wert nie, weil schon ihre eigene Kohärenz darunter liegt (Sachsen-Anhalt 12/2026:
    Binnen 0,883, zwischen den Teil-Storys 0,883). Absicherung: sehr nahe Centroids und gemeinsame Hauptakteure.
    gap_h: Abstand der Story-Anfänge in Stunden. Liegen sie weiter als FOLLOWUP_H auseinander, ist es ein Folgeereignis:
    dann nur absolut und mit demselben Zuschlag wie beim Clustern (keine Verkettung über Wochen)."""
    if link is None:
        return False
    if gap_h > FOLLOWUP_H:
        return link >= link_threshold + AGE_PENALTY * (gap_h - FOLLOWUP_H) / 24
    if link >= link_threshold:
        return True
    if intra_keep is None or intra_drop is None or min(n_keep, n_drop) < REL_MIN_ARTICLES:
        return False
    return csim >= REL_CENTROID and jaccard >= REL_JACCARD and link >= min(intra_keep, intra_drop) - REL_SLACK


def _jaccard(a: list[str] | None, b: list[str] | None) -> float:
    sa, sb = {x.lower() for x in a or []}, {x.lower() for x in b or []}
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


async def merge_pass(hours: int = 72, candidate_sim: float = 0.90, link_threshold: float = 0.912, title_hours: int = 6,
                     dry_run: bool = False) -> int | list[tuple[int, int, str]]:
    """Nachträgliches Zusammenführen fragmentierter Storys (z. B. DE/EN-Berichte zum selben Ereignis).

    Kandidaten über Centroid-Nähe, Entscheidung über Average-Linkage (mittlere Ähnlichkeit aller Artikelpaare,
    je Story höchstens SAMPLE Artikel) – absolut oder relativ zur Binnen-Kohärenz, siehe merge_decision.
    Zusätzlich Storys mit Überschriften-Treffer (title_match, Anfänge ≤ FOLLOWUP_H auseinander); title_hours = wie weit
    zurück neue Artikel dafür gesucht werden (stündlicher Lauf: wenige Stunden genügen).
    dry_run: nichts ändern, stattdessen [(keep, drop, Grund)] zurückgeben.
    """
    since = datetime.now(UTC) - timedelta(hours=hours)
    merged = 0
    # Überschriften-Treffer zwischen Storys (vor dem Lock ermitteln: die Suche dauert einige Sekunden)
    async with SessionLocal() as s:
        await s.execute(text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {"t": str(TITLE_TRGM)})
        rows = (await s.execute(
            text(TITLE_SQL.format(where="""x.state = 'clustered' AND coalesce(x.published_at, x.fetched_at) >= :tsince
                 AND y.story_id <> x.story_id AND EXISTS (SELECT 1 FROM stories sx WHERE sx.id = x.story_id AND sx.status = 'active')""")
                 .replace("SELECT x.id AS aid,", "SELECT x.id AS aid, x.story_id AS sx, (SELECT first_seen FROM stories WHERE id = x.story_id) AS fx,")),
            {"tsince": datetime.now(UTC) - timedelta(hours=title_hours), "w": TITLE_WINDOW_H, "minlen": TITLE_MIN_LEN},
        )).all()
    hits: dict[tuple[int, int], set[int]] = {}  # Story-Paar → Artikel mit Treffer
    for r in rows:
        if title_match(float(r.tsim), float(r.esim), r.ka, r.kb) and abs((r.fx - r.first_seen).total_seconds()) / 3600 <= FOLLOWUP_H:
            hits.setdefault((min(r.sx, r.story_id), max(r.sx, r.story_id)), set()).add(r.aid)
    title_pairs: list[tuple[int, int]] = []
    if hits:
        async with SessionLocal() as s:
            ids = list({x for pair in hits for x in pair})
            info = {r.id: r for r in (await s.execute(
                text("SELECT id, article_count AS n, centroid::text AS c FROM stories WHERE id = ANY(:ids)"), {"ids": ids})).all()}
            for (a, b), arts in hits.items():
                if a not in info or b not in info:
                    continue
                ca, cb = (np.array(json.loads(info[x].c), dtype=np.float32) for x in (a, b))
                if title_pair_ok(len(arts), info[a].n, info[b].n, float(ca @ cb / (np.linalg.norm(ca) * np.linalg.norm(cb)))):
                    title_pairs.append((a, b))
    async with SessionLocal() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_ID})
        pairs = (
            await s.execute(
                text(
                    """
                    WITH cand AS (
                      SELECT a.id AS keep, b.id AS drop, 1 - (a.centroid <=> b.centroid) AS csim
                      FROM stories a
                      JOIN LATERAL (
                        SELECT id, centroid FROM stories b
                        WHERE b.status = 'active' AND b.id > a.id AND b.last_updated >= :since
                        ORDER BY b.centroid <=> a.centroid LIMIT 10
                      ) b ON 1 - (a.centroid <=> b.centroid) >= :cand
                      WHERE a.status = 'active' AND a.last_updated >= :since
                    ),
                    ids AS (SELECT keep AS id FROM cand UNION SELECT drop FROM cand),
                    samp AS (
                      SELECT x.id, x.story_id, x.embedding FROM ids
                      JOIN LATERAL (SELECT id, story_id, embedding FROM articles
                                    WHERE story_id = ids.id AND state <> 'duplicate' AND embedding IS NOT NULL
                                    ORDER BY id DESC LIMIT :n) x ON true
                    ),
                    intra AS (
                      SELECT x.story_id, avg(1 - (x.embedding <=> y.embedding)) AS v
                      FROM samp x JOIN samp y ON x.story_id = y.story_id AND x.id < y.id GROUP BY x.story_id
                    )
                    SELECT c.keep, c.drop, c.csim,
                           (SELECT avg(1 - (x.embedding <=> y.embedding)) FROM samp x, samp y
                             WHERE x.story_id = c.keep AND y.story_id = c.drop) AS link,
                           ik.v AS intra_keep, id_.v AS intra_drop,
                           sk.article_count AS n_keep, sd.article_count AS n_drop, sk.top_entities AS ent_keep, sd.top_entities AS ent_drop,
                           abs(extract(epoch FROM sk.first_seen - sd.first_seen)) / 3600 AS gap_h
                    FROM cand c
                    JOIN stories sk ON sk.id = c.keep JOIN stories sd ON sd.id = c.drop
                    LEFT JOIN intra ik ON ik.story_id = c.keep LEFT JOIN intra id_ ON id_.story_id = c.drop
                    """
                ),
                {"since": since, "cand": candidate_sim, "n": SAMPLE},
            )
        ).all()
        pairs = [
            p for p in pairs
            if merge_decision(p.link, p.csim, p.intra_keep, p.intra_drop, p.n_keep, p.n_drop, _jaccard(p.ent_keep, p.ent_drop), link_threshold,
                              float(p.gap_h or 0))
        ]
        plan = [(p.keep, p.drop, "embedding") for p in sorted(pairs, key=lambda p: -(p.link or 0))]
        plan += [(a, b, "überschrift") for a, b in sorted(title_pairs)]
        if dry_run:
            return plan
        into: dict[int, int] = {}  # bereits zusammengeführt: drop → keep (Ketten im selben Lauf auflösen)

        def final(x: int) -> int:
            while x in into:
                x = into[x]
            return x

        touched: set[int] = set()
        for keep, drop, _why in plan:
            keep, drop = sorted((final(keep), final(drop)))
            if keep == drop:
                continue
            await merge_into(s, keep, drop)
            into[drop] = keep
            touched.discard(drop)
            touched.add(keep)
            merged += 1
        for sid in touched:
            await refresh_story(s, sid)
        await s.commit()
    if touched:
        from app.scoring.scorer import score_stories

        await score_stories(touched)
    return merged
