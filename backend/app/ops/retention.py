"""Datenaufbewahrung: alte Volltexte kürzen, alte Briefings und erledigte Jobs löschen (täglich, Fristen in der App).

Volltexte älterer Artikel werden geleert (Titel, Teaser, Embedding, Entitäten und Story-Zuordnung bleiben, Analysen
verweisen weiter auf die Artikel). Das hält die Datenbank klein, ohne Auswertungen zu verlieren.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.db.models import LlmSettings
from app.db.session import SessionLocal

log = logging.getLogger(__name__)


async def run_retention() -> dict:
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        now = datetime.now(UTC)
        out: dict[str, int] = {}
        if cfg.retention_fulltext_days > 0:
            r = await s.execute(
                text("update articles set body_text = null where body_text is not null and coalesce(published_at, fetched_at) < :t"),
                {"t": now - timedelta(days=cfg.retention_fulltext_days)},
            )
            out["fulltexts"] = r.rowcount or 0
        if cfg.retention_briefings_days > 0:
            r = await s.execute(text("delete from briefings where created_at < :t"), {"t": now - timedelta(days=cfg.retention_briefings_days)})
            out["briefings"] = r.rowcount or 0
        if cfg.retention_jobs_days > 0:
            r = await s.execute(
                text("""
                    delete from procrastinate_jobs j
                    where j.status in ('succeeded', 'failed', 'cancelled', 'aborted')
                      and not exists (select 1 from procrastinate_periodic_defers d where d.job_id = j.id)
                      and coalesce((select max(e.at) from procrastinate_events e where e.job_id = j.id), j.scheduled_at, now()) < :t
                """),
                {"t": now - timedelta(days=cfg.retention_jobs_days)},
            )
            out["jobs"] = r.rowcount or 0
        from app.ingest.boilerplate import prune

        out["boilerplate_lines"] = await prune(s)
        cfg.retention_last_run_at = now
        cfg.retention_last_status = (
            f"{out.get('fulltexts', 0)} Volltexte gekürzt, {out.get('briefings', 0)} Briefings und {out.get('jobs', 0)} erledigte Jobs gelöscht"
        )
        await s.commit()
    log.info("retention: %s", out)
    return out
