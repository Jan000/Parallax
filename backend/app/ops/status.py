"""Systemstatus für die App: Datenbank, Warteschlangen, Quellen, Speicher, Backups."""
from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

BACKUP_DIR = Path(os.environ.get("PARALLAX_BACKUP_DIR", "/backups"))
MEDIA_DIR = Path(os.environ.get("PARALLAX_MEDIA_DIR", "/data/media"))


def _dir_size(p: Path) -> int:
    total = 0
    if p.exists():
        for root, _dirs, files in os.walk(p):
            for f in files:
                try:
                    total += (Path(root) / f).stat().st_size
                except OSError:
                    pass
    return total


def backup_info() -> dict:
    last = None
    try:
        last = json.loads((BACKUP_DIR / "last.json").read_text())
    except (OSError, ValueError):
        pass
    files = sorted(BACKUP_DIR.glob("parallax_*.dump"), reverse=True) if BACKUP_DIR.exists() else []
    return {
        "available": BACKUP_DIR.exists(),
        "last": last,
        "pending": (BACKUP_DIR / ".request").exists(),
        "count": len(files),
        "bytes": sum(f.stat().st_size for f in files),
        "files": [{"name": f.name, "bytes": f.stat().st_size} for f in files[:5]],
    }


async def system_status(s) -> dict:
    q = lambda sql, **p: s.execute(text(sql), p)  # noqa: E731
    now = datetime.now(UTC)
    db_bytes = (await q("select pg_database_size(current_database())")).scalar()
    counts = dict((await q("""
        select 'articles', count(*) from articles union all
        select 'articles_24h', count(*) from articles where fetched_at > now() - interval '24 hours' union all
        select 'fulltexts', count(*) from articles where body_text is not null union all
        select 'stories_active', count(*) from stories where status = 'active' union all
        select 'analyses', count(*) from story_analyses union all
        select 'sources_active', count(*) from sources where active union all
        select 'dossiers', count(*) from dossiers union all
        select 'briefings', count(*) from briefings union all
        select 'chats', count(*) from chat_sessions
    """)).all())
    queues = [dict(r._mapping) for r in (await q("""
        select queue_name as queue,
               count(*) filter (where status = 'todo') as todo,
               count(*) filter (where status = 'doing') as doing,
               count(*) filter (where status = 'failed') as failed
        from procrastinate_jobs group by queue_name order by queue_name
    """)).all()]
    failed_recent = [dict(r._mapping) for r in (await q("""
        select j.task_name as task, max(e.at) as at, count(*) as n
        from procrastinate_jobs j join procrastinate_events e on e.job_id = j.id and e.type = 'failed'
        where e.at > :t group by j.task_name order by max(e.at) desc limit 10
    """, t=now - timedelta(hours=24))).all()]
    source_problems = [dict(r._mapping) for r in (await q("""
        select name, health->>'status' as status, health->>'last_error' as error, (health->>'consecutive_errors')::int as errors from sources
        where active and health->>'status' = 'error' order by name limit 20
    """)).all()]
    # Volltextquote (7 Tage, nur Text-Beiträge): je Bubble und Quellen mit niedriger Quote samt häufigstem Grund
    fulltext_by_bubble = [dict(r._mapping) for r in (await q("""
        select b.name as bubble, count(*) as articles,
               round(100.0 * avg((a.body_text is not null or coalesce(a.transcript_state, '') = 'done')::int))::int as percent
        from articles a join sources s on s.id = a.source_id join bubbles b on b.id = s.bubble_id
        where a.fetched_at > now() - interval '7 days' and a.state <> 'duplicate'
        group by b.name, b.sort order by b.sort
    """)).all()]
    fulltext_problems = [dict(r._mapping) for r in (await q("""
        with x as (
          select s.name, count(*) as articles, round(100.0 * avg((a.body_text is not null)::int))::int as percent,
                 mode() within group (order by a.extract_status) filter (where a.body_text is null) as reason
          from articles a join sources s on s.id = a.source_id
          where s.active and a.media_type = 'text' and a.state <> 'duplicate' and a.fetched_at > now() - interval '7 days'
          group by s.name having count(*) >= 10
        ) select * from x where percent < 50 order by percent, articles desc limit 25
    """)).all()]
    last_fetch = (await q("select max(fetched_at) from articles")).scalar()
    disk = shutil.disk_usage(MEDIA_DIR if MEDIA_DIR.exists() else "/")
    return {
        "now": now,
        "database_bytes": db_bytes,
        "counts": counts,
        "last_article_at": last_fetch,
        "queues": queues,
        "failed_24h": failed_recent,
        "source_problems": source_problems,
        "fulltext_by_bubble": fulltext_by_bubble,
        "fulltext_problems": fulltext_problems,
        "media_bytes": {"thumbs": _dir_size(MEDIA_DIR / "thumbs"), "work": _dir_size(MEDIA_DIR / "work"), "studies": _dir_size(MEDIA_DIR / "studies")},
        "disk": {"total": disk.total, "free": disk.free},
        "backup": backup_info(),
    }
