"""Startkatalog (config/*.yaml) in die DB übernehmen.

Standard: nur fehlende Bubbles/Quellen anlegen – in der App vorgenommene Änderungen bleiben erhalten.
`python -m app.db.seed --sync` überschreibt Metadaten bestehender Quellen mit dem YAML-Stand.
"""

import asyncio
import sys

import yaml
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models import Bubble, LlmSettings, Source
from app.db.session import SessionLocal

SOURCE_FIELDS = ("name", "url", "country", "language", "type", "lean_lr", "establishment", "paywall", "kind", "transcribe", "media_config")


async def seed(sync: bool = False) -> None:
    cfg = get_settings().config_dir
    bubbles = yaml.safe_load((cfg / "bubbles.yaml").read_text())
    sources = yaml.safe_load((cfg / "sources.yaml").read_text())

    async with SessionLocal() as s:
        by_slug = {b.slug: b for b in (await s.scalars(select(Bubble))).all()}
        for i, b in enumerate(bubbles):
            obj = by_slug.get(b["slug"])
            if obj is None:
                obj = Bubble(slug=b["slug"])
                s.add(obj)
                by_slug[b["slug"]] = obj
            elif not sync:
                continue
            obj.name, obj.color, obj.description, obj.sort = b["name"], b["color"], b.get("description"), i
            obj.side = b.get("side", "none")
        await s.flush()

        existing = {x.slug: x for x in (await s.scalars(select(Source))).all()}
        added = 0
        for src in sources:
            obj = existing.get(src["slug"])
            if obj is None:
                # „suggest: true“ = Vorschlag: startet inaktiv und wird in der App zum Aktivieren angeboten
                suggested = bool(src.get("suggest"))
                obj = Source(slug=src["slug"], active=not suggested, suggested=suggested, health={})
                s.add(obj)
                added += 1
            elif not sync:
                continue
            for f in SOURCE_FIELDS:
                if f in src:
                    setattr(obj, f, src[f])
            obj.feed_urls = src.get("feeds", [])
            obj.bubble_id = by_slug[src["bubble"]].id
            if "bubble2" in src:  # Grenzfall (siehe Migration 0035)
                obj.secondary_bubble_id = by_slug[src["bubble2"]].id

        if await s.get(LlmSettings, 1) is None:
            s.add(LlmSettings(id=1))
        await s.commit()
        print(f"seed: {len(bubbles)} bubbles, {added} neue Quellen (gesamt {len(sources)} im Katalog)")

        # Procrastinate-Schema einmalig anlegen
        has_jobs = (await s.execute(text("select to_regclass('procrastinate_jobs')"))).scalar()
    if not has_jobs:
        from app.jobs.app import app as job_app

        async with job_app.open_async():
            await job_app.schema_manager.apply_schema_async()
        print("seed: procrastinate-Schema angelegt")


if __name__ == "__main__":
    asyncio.run(seed(sync="--sync" in sys.argv))
