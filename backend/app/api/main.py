from fastapi import Depends, FastAPI
from sqlalchemy import text

from app.api import llm, sources, stories
from app.core.auth import require_token
from app.db.session import SessionLocal

app = FastAPI(title="Parallax", version="0.1.0")


@app.get("/health")
async def health() -> dict:
    async with SessionLocal() as s:
        await s.execute(text("select 1"))
    return {"status": "ok"}


protected = [Depends(require_token)]
app.include_router(sources.router, dependencies=protected)
app.include_router(stories.router, dependencies=protected)
app.include_router(llm.router, dependencies=protected)
