from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings, LlmUsage, Story
from app.db.session import get_session
from app.llm.budget import TZ, budget_state, period_starts
from app.llm.client import api_key_configured
from app.llm.pricing import DEFAULT_PRICES, price_for

router = APIRouter(tags=["llm"])


class LlmSettingsOut(BaseModel):
    enabled: bool
    primary_model: str
    fallback_model: str
    effort: str
    daily_budget_eur: float
    monthly_budget_eur: float
    warn_pct: int
    top_n_per_day: int
    min_sources: int
    usd_eur_rate: float
    api_key_configured: bool


class LlmSettingsUpdate(BaseModel):
    enabled: bool | None = None
    primary_model: str | None = None
    fallback_model: str | None = None
    effort: Literal["low", "medium", "high"] | None = None
    daily_budget_eur: Decimal | None = Field(None, ge=0)
    monthly_budget_eur: Decimal | None = Field(None, ge=0)
    warn_pct: int | None = Field(None, ge=1, le=100)
    top_n_per_day: int | None = Field(None, ge=0, le=500)
    min_sources: int | None = Field(None, ge=2, le=50)
    usd_eur_rate: Decimal | None = Field(None, gt=0)


class ModelInfo(BaseModel):
    id: str
    input_usd_mtok: float
    output_usd_mtok: float
    est_eur_per_analysis: float


def _out(cfg: LlmSettings) -> LlmSettingsOut:
    return LlmSettingsOut(
        **{k: getattr(cfg, k) for k in LlmSettingsOut.model_fields if k != "api_key_configured"}, api_key_configured=api_key_configured()
    )


@router.get("/settings/llm", response_model=LlmSettingsOut)
async def get_llm_settings(s: AsyncSession = Depends(get_session)):
    return _out(await s.get(LlmSettings, 1))


@router.put("/settings/llm", response_model=LlmSettingsOut)
async def update_llm_settings(body: LlmSettingsUpdate, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    for k, v in body.model_dump(exclude_unset=True).items():
        if k in ("primary_model", "fallback_model") and v and not v.startswith("claude-"):
            raise HTTPException(400, f"Unbekanntes Modell: {v}")
        setattr(cfg, k, v)
    cfg.updated_at = datetime.now(UTC)
    await s.commit()
    return _out(cfg)


@router.get("/llm/models", response_model=list[ModelInfo])
async def list_models(s: AsyncSession = Depends(get_session)):
    """Wählbare Modelle mit Preis und grober Kostenschätzung je Story-Analyse (~6k Input, ~4k Output inkl. Thinking)."""
    cfg = await s.get(LlmSettings, 1)
    out = []
    for m in DEFAULT_PRICES:
        p = price_for(m, cfg.price_overrides)
        est = Decimal(str((6000 * p.inp + 4000 * p.out) / 1_000_000)) * cfg.usd_eur_rate
        out.append(ModelInfo(id=m, input_usd_mtok=p.inp, output_usd_mtok=p.out, est_eur_per_analysis=est.quantize(Decimal("0.0001"))))
    return out


@router.get("/usage")
async def usage(s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    st = await budget_state(s, cfg)
    day0, month0 = period_starts()
    by = lambda col: select(col, func.count(), func.coalesce(func.sum(LlmUsage.cost_eur), 0), func.coalesce(func.sum(LlmUsage.tokens_in + LlmUsage.cache_read_tokens + LlmUsage.cache_write_tokens), 0), func.coalesce(func.sum(LlmUsage.tokens_out), 0)).where(LlmUsage.ts >= month0, LlmUsage.status == "ok").group_by(col)  # noqa: E731
    rows = lambda res: [{"key": k, "calls": n, "cost_eur": c, "tokens_in": ti, "tokens_out": to} for k, n, c, ti, to in res]  # noqa: E731
    since = datetime.now(UTC) - timedelta(days=30)
    local_day = func.date(func.timezone(str(TZ), LlmUsage.ts))
    daily = (
        await s.execute(select(local_day, func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.ts >= since).group_by(local_day).order_by(local_day))
    ).all()
    recent = (await s.scalars(select(LlmUsage).order_by(LlmUsage.ts.desc()).limit(25))).all()
    calls_today = await s.scalar(select(func.count()).where(LlmUsage.ts >= day0, LlmUsage.status == "ok"))
    return {
        "level": st.level,
        "spent_day_eur": st.spent_day,
        "spent_month_eur": st.spent_month,
        "daily_budget_eur": st.daily_budget,
        "monthly_budget_eur": st.monthly_budget,
        "day_pct": round(st.day_pct, 1),
        "month_pct": round(st.month_pct, 1),
        "warn_pct": st.warn_pct,
        "calls_today": calls_today,
        "by_purpose": rows((await s.execute(by(LlmUsage.purpose))).all()),
        "by_model": rows((await s.execute(by(func.coalesce(LlmUsage.served_model, LlmUsage.model)))).all()),
        "daily": [{"day": d.isoformat(), "cost_eur": c} for d, c in daily],
        "recent": [
            {
                "ts": r.ts,
                "model": r.served_model or r.model,
                "purpose": r.purpose,
                "ref_id": r.ref_id,
                "status": r.status,
                "tokens_in": r.tokens_in,
                "tokens_out": r.tokens_out,
                "cost_eur": r.cost_eur,
                "duration_ms": r.duration_ms,
                "detail": r.detail,
            }
            for r in recent
        ],
    }


@router.post("/stories/{story_id}/analyze")
async def analyze(
    story_id: int,
    model: str | None = Query(None, description="Modell erzwingen (z. B. für Vergleiche); sonst Budget-Guard"),
    dry_run: bool = False,
    s: AsyncSession = Depends(get_session),
):
    if await s.get(Story, story_id) is None:
        raise HTTPException(404)
    if model and not model.startswith("claude-"):
        raise HTTPException(400, "Unbekanntes Modell")
    from app.llm.analysis import analyze_story

    res = await analyze_story(story_id, model=model, dry_run=dry_run)
    return {"status": res.status, "model": res.model, "cost_eur": res.cost_eur, "detail": res.detail}
