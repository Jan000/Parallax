"""Creator-Modus: Skript, Faktenkarten (PNG) und Quellenblock."""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.creator import cards, generate as G
from app.db.models import CreatorOutput, LlmSettings
from app.db.session import get_session
from app.llm.client import api_key_configured, structured_call
from app.llm.pricing import DEFAULT_PRICES

router = APIRouter(tags=["creator"])


class CreatorIn(BaseModel):
    kind: Literal["story", "topic", "chat", "project"]
    ref_id: int
    seconds: Literal[30, 60, 90] = 60
    tone: Literal["sachlich", "locker", "jung"] = "sachlich"
    own_script: str | None = Field(None, max_length=6000)
    model: str | None = None
    override_budget: bool = False


async def _material(s, body: CreatorIn):
    try:
        m = await G.collect(s, body.kind, body.ref_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return m, *G.prompts(m, body.seconds, body.tone, body.own_script)


@router.post("/creator/preview")
async def preview(body: CreatorIn, s: AsyncSession = Depends(get_session)):
    from app.llm.quote import quote_models

    cfg = await s.get(LlmSettings, 1)
    m, system, user = await _material(s, body)
    quotes = await quote_models(s, cfg, list(DEFAULT_PRICES), system=system, user=user, schema=G.CreatorOut, purpose=G.PURPOSE,
                                default_output=G.DEFAULT_OUTPUT, max_tokens=G.MAX_TOKENS)
    return {"title": m.title, "sources": len(m.sources), "default_model": cfg.primary_model, "quotes": [q.dict() for q in quotes],
            "api_key_configured": api_key_configured()}


def _out(x: CreatorOutput) -> dict:
    return {"id": x.id, "kind": x.kind, "ref_id": x.ref_id, "params": x.params, "result": x.result, "model": x.model,
            "cost_eur": float(x.cost_eur or 0), "created_at": x.created_at}


@router.post("/creator")
async def create(body: CreatorIn, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    if body.model and body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    m, system, user = await _material(s, body)
    res = await structured_call(s, cfg, system=system, user=user, schema=G.CreatorOut, purpose=G.PURPOSE, ref_id=body.ref_id,
                                model=body.model, max_tokens=G.MAX_TOKENS, expected_output_tokens=G.DEFAULT_OUTPUT,
                                budget_mode="ignore" if (body.override_budget and body.model) else "auto")
    if res.status != "ok" or not res.parsed:
        raise HTTPException(409 if res.status == "blocked" else 502, res.detail or res.status)
    x = CreatorOutput(kind=body.kind, ref_id=body.ref_id, params=body.model_dump(exclude={"override_budget"}), result=G.finalize(res.parsed, m),
                      model=res.model, cost_eur=Decimal(str(res.cost_eur or 0)))
    s.add(x)
    await s.commit()
    return _out(x)


@router.get("/creator")
async def history(kind: str | None = None, ref_id: int | None = None, s: AsyncSession = Depends(get_session)):
    q = select(CreatorOutput).order_by(CreatorOutput.id.desc()).limit(30)
    if kind and ref_id:
        q = q.where(CreatorOutput.kind == kind, CreatorOutput.ref_id == ref_id)
    return [_out(x) for x in (await s.scalars(q)).all()]


@router.get("/creator/{cid}")
async def get_one(cid: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(CreatorOutput, cid)
    if x is None:
        raise HTTPException(404)
    return _out(x)


@router.get("/creator/{cid}/card/{n}.png")
async def card(cid: int, n: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(CreatorOutput, cid)
    cs = (x.result or {}).get("cards", []) if x else []
    if not 1 <= n <= len(cs):
        raise HTTPException(404)
    c, srcs = cs[n - 1], x.result.get("sources", {})
    names = []
    for r in c.get("refs", []):
        v = srcs.get(r)
        if v:
            names.append(v["name"] + (f", {v['date'][8:10]}.{v['date'][5:7]}.{v['date'][:4]}" if v.get("date") else ""))
    png = cards.render(c["text"], c["status"], c.get("by", ""), list(dict.fromkeys(names)), x.result.get("title") or "", n, len(cs))
    return Response(png, media_type="image/png", headers={"Content-Disposition": f'inline; filename="parallax-karte-{cid}-{n}.png"'})


class ExplainIn(BaseModel):
    kind: Literal["story", "topic"]
    ref_id: int = Field(description="Story-ID bzw. ID der Themen-Analyse")
    level: Literal["einfach", "standard", "experte"] = "einfach"
    force: bool = False


@router.post("/explain")
async def explain(body: ExplainIn, s: AsyncSession = Depends(get_session)):
    """Erklärstufe mit Glossar, Vorgeschichte, Medienkompetenz-Hinweis und Gliederung (Haiku, < 1 Cent, gespeichert)."""
    from app.creator.explain import explain as run

    try:
        return await run(s, body.kind, body.ref_id, body.level, body.force)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
