"""Studien-Archiv: alle je gefundenen/gelesenen Studien (Metadaten, Volltext, Originaldatei)."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Study
from app.db.session import get_session
from app.research.archive import card, search_archive
from app.research.studies import STUDY_DIR

router = APIRouter(tags=["studies"])


@router.get("/studies")
async def list_studies(
    q: str | None = None, fulltext_only: bool = False, offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
    s: AsyncSession = Depends(get_session),
):
    total = await s.scalar(select(func.count()).select_from(Study))
    with_text = await s.scalar(select(func.count()).select_from(Study).where(Study.fulltext.is_not(None)))
    return {"total": total, "with_fulltext": with_text, "studies": await search_archive(s, q, limit, offset, fulltext_only)}


@router.get("/studies/{study_id}")
async def get_study(study_id: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(Study, study_id)
    if x is None:
        raise HTTPException(404)
    meta = {k: v for k, v in (x.meta or {}).items() if k not in ("oa_candidates", "pmcid")}
    return {**card(x), "meta": meta, "abstract": x.abstract, "fulltext": x.fulltext, "fulltext_url": x.fulltext_url,
            "fulltext_status": x.fulltext_status, "first_seen_at": x.first_seen_at}


@router.get("/studies/{study_id}/file")
async def study_file(study_id: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(Study, study_id)
    if x is None or not x.file_path:
        raise HTTPException(404, "Keine Originaldatei archiviert")
    f = (STUDY_DIR.parent / x.file_path).resolve()
    if STUDY_DIR.resolve() not in f.parents or not f.exists():
        raise HTTPException(404)
    media = {".pdf": "application/pdf", ".html": "text/html", ".xml": "application/xml"}.get(f.suffix, "application/octet-stream")
    return FileResponse(f, media_type=media, filename=f.name)
