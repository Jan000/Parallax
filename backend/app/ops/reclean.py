"""Einmalige Nachbereinigung vorhandener Volltexte (nach Einführung der Boilerplate-Erkennung).

1. Wiederkehrende Zeilen je Quelle aus allen vorhandenen (noch ungereinigten) Volltexten neu lernen.
2. Volltexte bereinigen; Zustimmungsseiten statt Artikel verwerfen (→ Teaser).
3. Geänderte Artikel erhalten state='reenrich': Embedding und Entitäten werden neu berechnet, die Story bleibt.

Aufruf: sudo docker compose exec -T worker python -m app.ops.reclean [--dry-run]
"""
from __future__ import annotations

import asyncio
import logging
import sys
from collections import defaultdict

from sqlalchemy import text

from app.db.session import SessionLocal
from app.ingest.boilerplate import CONSENT_TEXT, clean_body, learn, learned_hashes
from app.ingest.extract import MIN_FULLTEXT

log = logging.getLogger(__name__)


async def reclean(dry_run: bool = False) -> dict:
    stats: dict[str, int] = defaultdict(int)
    async with SessionLocal() as s:
        rows = (
            await s.execute(text(
                """SELECT id, source_id, body_text, coalesce(lead, '') AS lead, state, coalesce(published_at, fetched_at) AS at
                   FROM articles WHERE body_text IS NOT NULL ORDER BY id"""
            ))
        ).all()
        by_src: dict[int, list[tuple]] = defaultdict(list)
        for r in rows:
            by_src[r.source_id].append((r.body_text, r.at))
        await s.execute(text("DELETE FROM source_boilerplate"))
        for sid, items in by_src.items():
            await learn(s, sid, items)
        learned = await learned_hashes(s, by_src)
        stats["learned_lines"] = sum(len(v) for v in learned.values())
        for r in rows:
            stats["checked"] += 1
            consent = bool(CONSENT_TEXT.search(r.body_text[:600]))
            body = None if consent else clean_body(r.body_text, learned.get(r.source_id, set()))
            if body == r.body_text:
                continue
            ok = bool(body) and len(body) >= MIN_FULLTEXT and len(body) > 1.5 * len(r.lead)
            new_state = "reenrich" if r.state in ("clustered", "enriched") else r.state
            if consent:
                stats["consent"] += 1
            elif not ok:
                stats["now_teaser"] += 1
            else:
                stats["cleaned"] += 1
            if dry_run:
                continue
            if ok:
                await s.execute(
                    text("UPDATE articles SET body_text = :b, state = :st WHERE id = :id"), {"b": body, "st": new_state, "id": r.id}
                )
            else:
                await s.execute(
                    text(
                        """UPDATE articles SET body_text = NULL, body_tsv = NULL, is_teaser_only = true, state = :st,
                                  extract_status = :es WHERE id = :id"""
                    ),
                    {"st": new_state, "es": "consent" if consent else "teaser", "id": r.id},
                )
        if dry_run:
            await s.rollback()
        else:
            await s.commit()
    log.info("reclean: %s", dict(stats))
    return dict(stats)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(asyncio.run(reclean(dry_run="--dry-run" in sys.argv)))
