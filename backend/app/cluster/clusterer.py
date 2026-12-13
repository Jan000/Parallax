"""Inkrementelles Online-Clustering von Artikeln zu Storys (Story = ein konkretes Ereignis samt Reaktionen).

Zuordnung per „Rückhalt“ (choose_story): Ein Artikel kommt nur in eine Story, wenn mindestens SUP_K ihrer Artikel ihm
stark ähneln (≥ SUP_SIM, bei kleineren Storys alle). Ein einzelner Brückenartikel reicht also nicht – das verhindert
Ketten wie „Wetter Berlin → Glätte → Wettervorhersage“. Ab FOLLOWUP_H nach Story-Beginn steigt die nötige Ähnlichkeit
je Tag um AGE_PENALTY; Folgeereignisse werden eigene Storys und hängen über das Dachthema zusammen.
Wortgleiche Agenturmeldungen anderer Quellen (title_match) zählen in den ersten FOLLOWUP_H als voller Rückhalt.

Kalibriert 12/2026 an 7 Tagen (40 000 Artikel) gegen ~5000 von Haiku beurteilte Artikelpaare: Anteil der Story-Nachbarn
eines Artikels, die wirklich dasselbe Ereignis betreffen, 54 % (vorher: max. Ähnlichkeit + Mittelpunkt + relative
Zusammenführung großer Storys) → 82 %; Story-Mittelpunkte taugen nicht als Kriterium (große Storys werden zum Themenvektor).
"""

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

# Clustern und Zusammenführen ändern dieselben Zeilen (articles/stories) → nacheinander statt Deadlock
LOCK_ID = 4_242_001
SUP_SIM, SUP_K = 0.92, 2
FOLLOWUP_H, AGE_PENALTY = 24, 0.04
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
    sims: list[float]  # Ähnlichkeiten der Nachbarn aus dieser Story
    size: int  # Artikel der Story
    first_seen: datetime | None = None
    title_hit: bool = False


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = {x.lower() for x in a}, {x.lower() for x in b}
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def age_penalty(first_seen: datetime | None, ts: datetime) -> float:
    """Zuschlag auf die nötige Ähnlichkeit für Storys, die schon länger als FOLLOWUP_H laufen (AGE_PENALTY je Tag)."""
    if first_seen is None:
        return 0.0
    hours = (ts - first_seen).total_seconds() / 3600 - FOLLOWUP_H
    return AGE_PENALTY * hours / 24 if hours > 0 else 0.0


def choose_story(cands: list[Candidate], ts: datetime) -> int | None:
    """Story mit ausreichendem Rückhalt wählen (meiste starke Nachbarn, dann höchste Ähnlichkeit), sonst None."""
    best, key = None, None
    for c in cands:
        p = age_penalty(c.first_seen, ts)
        support = sum(1 for x in c.sims if x >= SUP_SIM + p) + (2 if c.title_hit and p == 0 else 0)
        if support >= min(SUP_K, max(1, c.size)):
            k = (support, max(c.sims, default=0.0))
            if key is None or k > key:
                best, key = c.story_id, k
    return best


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
                SELECT nn.story_id, array_agg(nn.sim) AS sims, st.article_count, st.first_seen
                FROM nn JOIN stories st ON st.id = nn.story_id AND st.status = 'active'
                GROUP BY nn.story_id, st.article_count, st.first_seen
                """
            ),
            {"emb": str(emb), "aid": exclude_article, "t0": ts - window, "t1": ts + window},
        )
    ).all()
    return [Candidate(r.story_id, [float(x) for x in r.sims], r.article_count, r.first_seen) for r in rows]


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
            by = {c.story_id: c for c in cands}
            for sid, first_seen in titled.items():
                if sid in by:
                    by[sid].title_hit = True
                else:
                    n = await s.scalar(select(Story.article_count).where(Story.id == sid))
                    by[sid] = Candidate(sid, [], n or 1, first_seen, True)
            best = choose_story(list(by.values()), ts)
            if best is not None:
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


SAMPLE = 40  # Artikel je Story für die Linkage (die neuesten)


def merge_decision(link: float | None, gap_h: float, link_threshold: float = 0.93) -> bool:
    """Zusammenführen nur absolut: mittlere Ähnlichkeit aller Artikelpaare ≥ link_threshold und Story-Anfänge höchstens
    FOLLOWUP_H auseinander. Die frühere „relative“ Regel für große Storys (Paare so ähnlich wie innerhalb der Storys)
    verband Teilereignisse eines Themas (Wahl, Kabinett, Proteste …) und entfällt; ebenso das Zusammenführen über
    Überschriften (senkte in der Auswertung die Genauigkeit, ohne nennenswert Recall zu bringen).
    Schwelle 0,93: Vorschläge mit 0,912–0,93 betrafen nur zu 56–67 % dasselbe Ereignis (Haiku-Stichprobe 12/2026)."""
    return link is not None and gap_h <= FOLLOWUP_H and link >= link_threshold


async def merge_pass(hours: int = 72, candidate_sim: float = 0.90, link_threshold: float = 0.93,
                     dry_run: bool = False) -> int | list[tuple[int, int, str]]:
    """Nachträgliches Zusammenführen fragmentierter Storys (z. B. DE/EN-Berichte zum selben Ereignis, parallel
    entstandene Storys). Kandidaten über Centroid-Nähe, Entscheidung per Average-Linkage (siehe merge_decision).
    dry_run: nichts ändern, stattdessen [(keep, drop, Grund)] zurückgeben."""
    since = datetime.now(UTC) - timedelta(hours=hours)
    merged = 0
    async with SessionLocal() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_ID})
        pairs = (
            await s.execute(
                text(
                    """
                    WITH cand AS (
                      SELECT a.id AS keep, b.id AS drop, abs(extract(epoch FROM a.first_seen - b.first_seen)) / 3600 AS gap_h
                      FROM stories a
                      JOIN LATERAL (
                        SELECT id, centroid, first_seen FROM stories b
                        WHERE b.status = 'active' AND b.id > a.id AND b.last_updated >= :since
                        ORDER BY b.centroid <=> a.centroid LIMIT 10
                      ) b ON 1 - (a.centroid <=> b.centroid) >= :cand
                      WHERE a.status = 'active' AND a.last_updated >= :since
                    ),
                    c2 AS (SELECT * FROM cand WHERE gap_h <= :gap),
                    ids AS (SELECT keep AS id FROM c2 UNION SELECT drop FROM c2),
                    samp AS (
                      SELECT x.id, x.story_id, x.embedding FROM ids
                      JOIN LATERAL (SELECT id, story_id, embedding FROM articles
                                    WHERE story_id = ids.id AND state <> 'duplicate' AND embedding IS NOT NULL
                                    ORDER BY id DESC LIMIT :n) x ON true
                    )
                    SELECT c.keep, c.drop, c.gap_h,
                           (SELECT avg(1 - (x.embedding <=> y.embedding)) FROM samp x, samp y
                             WHERE x.story_id = c.keep AND y.story_id = c.drop) AS link
                    FROM c2 c
                    """
                ),
                {"since": since, "cand": candidate_sim, "n": SAMPLE, "gap": FOLLOWUP_H},
            )
        ).all()
        pairs = [p for p in pairs if merge_decision(p.link, float(p.gap_h or 0), link_threshold)]
        plan = [(p.keep, p.drop, f"Linkage {p.link:.3f}") for p in sorted(pairs, key=lambda p: -(p.link or 0))]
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
