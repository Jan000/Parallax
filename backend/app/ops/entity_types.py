"""Namensregister (entity_names) für den Bestand füllen: spaCy-Label je Schreibweise nachberechnen.

articles.entities bleibt unverändert; es wird nur gezählt, als welcher Typ (PER/ORG/LOC …) ein Name erkannt wird.
Aufruf (im Worker-Container, lädt die spaCy-Modelle): python -m app.ops.entity_types [--days 60]
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.db.models import Article
from app.db.session import SessionLocal
from app.nlp.enrich import article_text, extract_entities_labeled, record_labels


async def main(days: int, batch: int = 400) -> None:
    since = datetime.now(UTC) - timedelta(days=days)
    async with SessionLocal() as s:  # Zählungen neu aufbauen (KI-Felder bleiben)
        await s.execute(text("UPDATE entity_names SET ner_counts = '{}'::jsonb"))
        await s.commit()
    last, done = 0, 0
    while True:
        async with SessionLocal() as s:
            arts = (await s.scalars(
                select(Article).where(Article.id > last, Article.fetched_at >= since, Article.state != "duplicate")
                .order_by(Article.id).limit(batch)
            )).unique().all()
            if not arts:
                break
            langs = ["de" if (a.language or "de").startswith("de") else "en" for a in arts]
            labeled = await asyncio.to_thread(extract_entities_labeled, [article_text(a, 1500) for a in arts], langs)
            await record_labels(s, labeled)
            await s.commit()
            last, done = arts[-1].id, done + len(arts)
            print(f"{done} Artikel", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=60)
    asyncio.run(main(p.parse_args().days))
