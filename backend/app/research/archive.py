"""Studien-Archiv: Suche und Ausgabe für Chat-Werkzeug und API."""
from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Study


def card(x: Study) -> dict:
    m = x.meta or {}
    return {
        "id": x.openalex_id or x.doi, "db_id": x.id, "title": x.title, "year": x.year, "type": m.get("type"),
        "venue": m.get("venue"), "authors": m.get("authors"), "url": m.get("url"), "retracted": m.get("retracted", False),
        "has_fulltext": bool(x.fulltext), "fulltext_source": x.fulltext_source, "fulltext_chars": len(x.fulltext or ""),
        "has_file": bool(x.file_path), "use_count": x.use_count, "last_used_at": x.last_used_at,
    }


async def search_archive(s: AsyncSession, query: str | None, limit: int = 20, offset: int = 0, fulltext_only: bool = False) -> list[dict]:
    stmt = select(Study)
    if query:
        like = f"%{query}%"
        tsq = func.websearch_to_tsquery("simple", query)
        doc = func.to_tsvector("simple", func.coalesce(Study.title, "") + " " + func.coalesce(Study.abstract, "") + " " + func.left(func.coalesce(Study.fulltext, ""), 200000))
        stmt = stmt.where(or_(doc.op("@@")(tsq), Study.title.ilike(like), Study.doi.ilike(like)))
    if fulltext_only:
        stmt = stmt.where(Study.fulltext.is_not(None))
    stmt = stmt.order_by(Study.use_count.desc() if not query else Study.last_used_at.desc(), Study.last_used_at.desc()).offset(offset).limit(limit)
    return [card(x) for x in (await s.scalars(stmt)).all()]
