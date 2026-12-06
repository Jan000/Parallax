"""Entitäten für bestehende Artikel neu berechnen und Storys aktualisieren (nach Änderungen an der NER-Normalisierung).

Aufruf: python -m app.nlp.backfill
"""

import asyncio

from sqlalchemy import select

from app.cluster.clusterer import refresh_story
from app.db.models import Article, Story
from app.db.session import SessionLocal
from app.nlp.enrich import article_text, extract_entities
from app.scoring.scorer import rank_top_stories


async def main(batch: int = 500) -> None:
    last = 0
    while True:
        async with SessionLocal() as s:
            arts = (await s.scalars(select(Article).where(Article.id > last, Article.embedding.is_not(None)).order_by(Article.id).limit(batch))).unique().all()
            if not arts:
                break
            langs = ["de" if (a.language or "de").startswith("de") else "en" for a in arts]
            ents = await asyncio.to_thread(extract_entities, [article_text(a, 1500) for a in arts], langs)
            for a, e in zip(arts, ents):
                a.entities = e
            last = arts[-1].id
            await s.commit()
    async with SessionLocal() as s:
        for sid in (await s.scalars(select(Story.id).where(Story.status == "active"))).all():
            await refresh_story(s, sid)
        await s.commit()
    print("top:", await rank_top_stories())


if __name__ == "__main__":
    asyncio.run(main())
