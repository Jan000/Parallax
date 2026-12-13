from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text

from app.api import actors, insights, briefings, charts, creator, projects, chat, studies, system, dossiers, groups, library, media, llm, sources, speech, stories, topics
from app.core.auth import require_token
from app.db.session import SessionLocal

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Procrastinate-Verbindung, damit die API Hintergrundjobs (Themen-Analysen) einreihen kann
    from app.jobs.app import app as job_app

    async with job_app.open_async():
        yield


app = FastAPI(title="Parallax", version="0.2.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    async with SessionLocal() as s:
        await s.execute(text("select 1"))
    return {"status": "ok"}


protected = [Depends(require_token)]
app.include_router(sources.router, dependencies=protected)
app.include_router(stories.router, dependencies=protected)
app.include_router(llm.router, dependencies=protected)
app.include_router(topics.router, dependencies=protected)
app.include_router(library.router, dependencies=protected)
app.include_router(dossiers.router, dependencies=protected)
app.include_router(groups.router, dependencies=protected)
app.include_router(media.router, dependencies=protected)
app.include_router(chat.router, dependencies=protected)
app.include_router(speech.router, dependencies=protected)
app.include_router(briefings.router, dependencies=protected)
app.include_router(system.router, dependencies=protected)
app.include_router(studies.router, dependencies=protected)
app.include_router(actors.router, dependencies=protected)
app.include_router(insights.router, dependencies=protected)
app.include_router(projects.router, dependencies=protected)
app.include_router(creator.router, dependencies=protected)
app.include_router(charts.router, dependencies=protected)
