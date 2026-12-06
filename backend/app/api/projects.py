"""Recherche-Projekte und Quellenverzeichnis."""
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Project, ProjectItem
from app.db.session import get_session
from app.projects import service

router = APIRouter(tags=["projects"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=4000)


class ItemIn(BaseModel):
    kind: Literal["story", "topic", "dossier", "chat", "study", "article", "actor", "url", "note"]
    ref_id: int | None = None
    ref_text: str | None = Field(None, max_length=2000)
    title: str | None = Field(None, max_length=500)
    note: str | None = Field(None, max_length=20000)


class NoteIn(BaseModel):
    note: str | None = Field(None, max_length=20000)
    title: str | None = Field(None, max_length=500)


def _item(x: ProjectItem) -> dict:
    return {"id": x.id, "kind": x.kind, "ref_id": x.ref_id, "ref_text": x.ref_text, "title": x.title, "note": x.note, "created_at": x.created_at}


async def _touch(s: AsyncSession, pid: int) -> Project:
    p = await s.get(Project, pid)
    if p is None:
        raise HTTPException(404, "Projekt nicht gefunden")
    p.updated_at = datetime.now(UTC)
    return p


@router.get("/projects")
async def list_projects(s: AsyncSession = Depends(get_session)):
    counts = dict((await s.execute(select(ProjectItem.project_id, func.count()).group_by(ProjectItem.project_id))).all())
    ps = (await s.scalars(select(Project).order_by(Project.updated_at.desc()))).all()
    return [{"id": p.id, "name": p.name, "description": p.description, "items": counts.get(p.id, 0), "updated_at": p.updated_at} for p in ps]


@router.post("/projects", status_code=201)
async def create_project(body: ProjectIn, s: AsyncSession = Depends(get_session)):
    p = Project(name=body.name.strip(), description=body.description)
    s.add(p)
    await s.commit()
    return {"id": p.id, "name": p.name, "description": p.description, "items": 0, "updated_at": p.updated_at}


@router.get("/projects/{pid}")
async def get_project(pid: int, s: AsyncSession = Depends(get_session)):
    p = await s.get(Project, pid)
    if p is None:
        raise HTTPException(404)
    items = (await s.scalars(select(ProjectItem).where(ProjectItem.project_id == pid).order_by(ProjectItem.created_at.desc()))).all()
    return {"id": p.id, "name": p.name, "description": p.description, "updated_at": p.updated_at, "items": [_item(x) for x in items]}


@router.patch("/projects/{pid}")
async def update_project(pid: int, body: ProjectIn, s: AsyncSession = Depends(get_session)):
    p = await _touch(s, pid)
    p.name, p.description = body.name.strip(), body.description
    await s.commit()
    return {"id": p.id}


@router.delete("/projects/{pid}", status_code=204)
async def delete_project(pid: int, s: AsyncSession = Depends(get_session)):
    p = await s.get(Project, pid)
    if p:
        await s.delete(p)
        await s.commit()


async def add(s: AsyncSession, pid: int, body: ItemIn) -> ProjectItem:
    await _touch(s, pid)
    if body.kind not in ("note", "url", "actor") and not body.ref_id:
        raise HTTPException(422, "ref_id fehlt")
    if body.kind in ("story", "topic", "dossier", "chat", "study", "article"):
        dup = await s.scalar(select(ProjectItem).where(ProjectItem.project_id == pid, ProjectItem.kind == body.kind, ProjectItem.ref_id == body.ref_id))
        if dup:
            return dup
    title = body.title or ((body.note or "").strip().splitlines()[0][:80] if body.kind == "note" and body.note else None) \
        or await service.title_of(s, body.kind, body.ref_id, body.ref_text)
    x = ProjectItem(project_id=pid, kind=body.kind, ref_id=body.ref_id, ref_text=body.ref_text, title=title, note=body.note)
    s.add(x)
    await s.commit()
    return x


@router.post("/projects/{pid}/items", status_code=201)
async def add_item(pid: int, body: ItemIn, s: AsyncSession = Depends(get_session)):
    return _item(await add(s, pid, body))


@router.patch("/projects/{pid}/items/{iid}")
async def update_item(pid: int, iid: int, body: NoteIn, s: AsyncSession = Depends(get_session)):
    x = await s.get(ProjectItem, iid)
    if x is None or x.project_id != pid:
        raise HTTPException(404)
    await _touch(s, pid)
    x.note = body.note
    if body.title:
        x.title = body.title
    await s.commit()
    return _item(x)


@router.delete("/projects/{pid}/items/{iid}", status_code=204)
async def delete_item(pid: int, iid: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(ProjectItem, iid)
    if x and x.project_id == pid:
        await s.delete(x)
        await _touch(s, pid)
        await s.commit()


@router.get("/projects/{pid}/bibliography", response_class=PlainTextResponse)
async def bibliography(pid: int, style: Literal["apa", "harvard", "din", "bibtex", "ris"] = Query("apa"), s: AsyncSession = Depends(get_session)):
    p = await s.get(Project, pid)
    if p is None:
        raise HTTPException(404)
    items = (await s.scalars(select(ProjectItem).where(ProjectItem.project_id == pid).order_by(ProjectItem.created_at))).all()
    refs = await service.collect(s, list(items))
    return PlainTextResponse(service.bibliography(refs, style) or "Keine zitierfähigen Quellen im Projekt.\n",
                             media_type="text/plain; charset=utf-8")
