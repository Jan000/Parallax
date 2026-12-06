"""Dossier-Matcher: ordnet Artikel Dossiers zu (Live-Ticker, ohne LLM, kostenlos).

Ein Artikel passt, wenn mindestens eines gilt:
- Stichwort: eines der Stichwörter steht in Titel/Vorspann (Wortanfänge, mehrere Wörter je Stichwort = alle nötig)
- Entität: eine der Dossier-Entitäten (Person/Organisation/Ort) wurde im Artikel erkannt
- Semantik: Cosinus-Ähnlichkeit zur Dossier-Beschreibung (Seed) ≥ Schwelle
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.db.models import Dossier
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

LIVE_WINDOW_H = 6  # bei jedem Lauf werden Artikel der letzten Stunden geprüft (Duplikate verhindert der Primärschlüssel)


def keywords_tsquery(keywords: list[str]) -> str | None:
    from app.llm.topics import prefix_tsquery

    parts = [q for q in (prefix_tsquery(k) for k in keywords if k.strip()) if q]
    return " | ".join(f"({p})" for p in parts) if parts else None


@dataclass
class MatchSpec:
    keywords: list[str]
    entities: list[str]
    seed: list[float] | None
    threshold: float


_MATCH_SQL = """
SELECT a.id, a.title, a.published_at, a.fetched_at, s.name AS source_name,
       (CAST(:kwq AS text) IS NOT NULL AND a.tsv @@ to_tsquery('simple', coalesce(CAST(:kwq AS text), 'x'))) AS kw,
       (cardinality(CAST(:ents AS text[])) > 0 AND EXISTS (SELECT 1 FROM unnest(a.entities) e WHERE lower(e) = ANY(CAST(:ents AS text[])))) AS ent,
       CASE WHEN CAST(:seed AS vector) IS NULL OR a.embedding IS NULL THEN 0
            ELSE 1 - (a.embedding <=> CAST(:seed AS vector)) END AS sim
FROM articles a JOIN sources s ON s.id = a.source_id
WHERE a.fetched_at >= :since AND a.state IN ('enriched', 'clustered') AND a.duplicate_of IS NULL
"""


def _params(spec: MatchSpec, since: datetime) -> dict:
    return {
        "kwq": keywords_tsquery(spec.keywords),
        "ents": [e.strip().lower() for e in spec.entities if e.strip()],
        "seed": str(spec.seed) if spec.seed else None,
        "since": since,
    }


def _reason(kw: bool, ent: bool, sim: float, th: float) -> str | None:
    r = [n for n, ok in (("Stichwort", kw), ("Entität", ent), ("Ähnlichkeit", sim >= th)) if ok]
    return "+".join(r) or None


async def find_matches(s, spec: MatchSpec, since: datetime) -> list[dict]:
    """Treffer im Zeitraum (ohne zu speichern) – für die Vorschau beim Anlegen/Bearbeiten."""
    rows = (await s.execute(text(_MATCH_SQL + " ORDER BY coalesce(a.published_at, a.fetched_at) DESC"), _params(spec, since))).all()
    out = []
    for r in rows:
        reason = _reason(r.kw, r.ent, float(r.sim), spec.threshold)
        if reason:
            score = max(1.0 if r.kw else 0.0, 0.95 if r.ent else 0.0, float(r.sim))
            out.append({"id": r.id, "title": r.title, "source_name": r.source_name, "published_at": r.published_at or r.fetched_at,
                        "reason": reason, "score": round(score, 3), "sim": round(float(r.sim), 3)})
    return out


def spec_of(d: Dossier) -> MatchSpec:
    return MatchSpec(list(d.keywords or []), list(d.entities or []), list(d.seed_embedding) if d.seed_embedding is not None else None, d.match_threshold)


async def match_dossier(s, d: Dossier, since: datetime, backfill: bool = False) -> int:
    """Treffer seit `since` im Ticker speichern. Live: matched_at = jetzt (für den Live-Stream);
    Rückblick beim Anlegen: matched_at = Veröffentlichung (damit der Ticker chronologisch bleibt und nichts „live“ aufpoppt)."""
    hits = await find_matches(s, spec_of(d), since)
    if not hits:
        return 0
    res = await s.execute(
        text(
            """INSERT INTO dossier_ticker (dossier_id, article_id, matched_at, match_score, match_reason)
               SELECT :d, x.id, CASE WHEN :backfill THEN x.ts ELSE now() END, x.score, x.reason
               FROM unnest(CAST(:ids AS bigint[]), CAST(:ts AS timestamptz[]), CAST(:scores AS float8[]), CAST(:reasons AS text[]))
                    AS x(id, ts, score, reason)
               ON CONFLICT DO NOTHING RETURNING article_id"""
        ),
        {
            "d": d.id, "backfill": backfill,
            "ids": [h["id"] for h in hits], "ts": [h["published_at"] for h in hits],
            "scores": [h["score"] for h in hits], "reasons": [h["reason"][:32] for h in hits],
        },
    )
    return len(res.all())


async def match_recent() -> dict[int, int]:
    """Alle aktiven Dossiers gegen die Artikel der letzten Stunden prüfen (läuft jede Minute nach dem Anreichern)."""
    since = datetime.now(UTC) - timedelta(hours=LIVE_WINDOW_H)
    out: dict[int, int] = {}
    async with SessionLocal() as s:
        for d in (await s.scalars(select(Dossier).where(Dossier.active))).all():
            try:
                n = await match_dossier(s, d, since)
                if n:
                    out[d.id] = n
            except Exception:
                log.exception("Matcher für Dossier %s fehlgeschlagen", d.id)
                await s.rollback()
        await s.commit()
    return out
