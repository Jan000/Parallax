"""Einmalig: Video-/Audio-Beiträge neu einbetten und neu zuordnen (nach Einführung von enrich.clean_media_lead).

Vorher bestimmten die je Kanal gleichen Beschreibungsblöcke (Hashtags, „Abonniere …“, Kanal-Links) das Embedding, und alle
Videos eines Kanals landeten in einer Sammel-Story. Betroffen sind Beiträge in Storys, die überwiegend aus Videos/Audio
bestehen. Ablauf: neues Embedding → story_id leeren, state='enriched' → Clustering ordnet neu zu → alte Storys neu
berechnen (leere werden archiviert).

Aufruf: sudo docker compose exec -T worker python -m app.ops.recluster_media [--days 7] [--dry-run]
"""
from __future__ import annotations

import asyncio
import logging
import sys

from sqlalchemy import select, text

from app.cluster.clusterer import cluster_pending, refresh_story
from app.db.models import Article
from app.db.session import SessionLocal
from app.nlp.enrich import article_text, embed_texts

log = logging.getLogger(__name__)
MIN_MEDIA_SHARE, MIN_STORY = 0.5, 5


async def recluster_media(days: int = 7, dry_run: bool = False) -> dict:
    async with SessionLocal() as s:
        ids = (await s.execute(text(
            """WITH st AS (
                 SELECT story_id FROM articles WHERE story_id IS NOT NULL GROUP BY story_id
                 HAVING count(*) >= :n AND count(*) FILTER (WHERE media_type <> 'text')::float / count(*) >= :share)
               SELECT a.id, a.story_id FROM articles a JOIN st USING (story_id)
               WHERE a.media_type <> 'text' AND a.state = 'clustered'
                 AND coalesce(a.published_at, a.fetched_at) > now() - make_interval(days => :d)"""),
            {"n": MIN_STORY, "share": MIN_MEDIA_SHARE, "d": days})).all()
    old_stories = {r.story_id for r in ids}
    stats = {"articles": len(ids), "stories_before": len(old_stories)}
    if dry_run or not ids:
        return stats
    for i in range(0, len(ids), 128):
        chunk = [r.id for r in ids[i:i + 128]]
        async with SessionLocal() as s:
            arts = (await s.scalars(select(Article).where(Article.id.in_(chunk)))).all()
            vecs = await asyncio.to_thread(embed_texts, [article_text(a) for a in arts])
            for a, v in zip(arts, vecs):
                a.embedding, a.story_id, a.state = v, None, "enriched"
            await s.commit()
    while (res := await cluster_pending(batch=300))["assigned"] + res["new_stories"]:
        log.info("neu zugeordnet: %s", res)
    async with SessionLocal() as s:
        for sid in old_stories:
            await refresh_story(s, sid)
        await s.commit()
    from app.scoring.scorer import score_stories

    await score_stories(old_stories)
    async with SessionLocal() as s:
        stats["new_story_count"] = await s.scalar(text("SELECT count(DISTINCT story_id) FROM articles WHERE id = ANY(:ids)"), {"ids": [r.id for r in ids]})
        stats["largest_new_story"] = await s.scalar(text(
            "SELECT max(n) FROM (SELECT count(*) n FROM articles WHERE id = ANY(:ids) GROUP BY story_id) x"), {"ids": [r.id for r in ids]})
    return stats


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 7
    print(asyncio.run(recluster_media(days, dry_run="--dry-run" in sys.argv)))
