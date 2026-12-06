"""Sprechtexte für die Vorlesefunktion der App (Handy-TTS)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.speech import text as sp

router = APIRouter(tags=["speech"])


@router.get("/speech/story/{story_id}")
async def story(story_id: int, sources: bool = True, s: AsyncSession = Depends(get_session)):
    from app.api.stories import _bubble_dicts, get_story

    return sp.story_speech((await get_story(story_id, s)).model_dump(), await _bubble_dicts(s), sources)


@router.get("/speech/topic/{topic_id}")
async def topic(topic_id: int, sources: bool = True, s: AsyncSession = Depends(get_session)):
    from app.api.stories import _bubble_dicts
    from app.api.topics import get_topic

    t = await get_topic(topic_id, s)
    if not t.get("result"):
        raise HTTPException(409, "Analyse ist noch nicht fertig")
    return sp.topic_speech(t, await _bubble_dicts(s), sources)


@router.get("/speech/dossier/{dossier_id}")
async def dossier(dossier_id: int, sources: bool = True, s: AsyncSession = Depends(get_session)):
    from app.api.dossiers import get_dossier
    from app.api.stories import _bubble_dicts

    d = await get_dossier(dossier_id, None, s)
    if not d["current"]:
        raise HTTPException(409, "Dossier hat noch keinen Stand")
    return sp.dossier_speech(d, await _bubble_dicts(s), sources)


@router.get("/speech/article/{article_id}")
async def article(article_id: int, s: AsyncSession = Depends(get_session)):
    from app.api.media import article_text

    return sp.article_speech(await article_text(article_id, s))


class TextIn(BaseModel):
    title: str = Field(max_length=300)
    text: str = Field(max_length=60000)


@router.post("/speech/text")
async def free_text(body: TextIn):
    """Beliebiger Markdown-Text (z. B. Chat-Antwort) → Abschnitte und Sätze."""
    return sp.markdown_speech(body.title, body.text)
