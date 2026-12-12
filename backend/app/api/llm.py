from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings, LlmUsage, Story
from app.db.session import get_session
from app.llm.budget import OWN_BUDGET, TZ, budget_state, period_starts
from app.llm.client import api_key_configured
from app.llm.credit import credit_state
from app.llm.pricing import DEFAULT_PRICES, price_for
from app.llm.schedule import INTERVALS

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
    story_max_articles: int = 24
    verify_enabled: bool = True
    verify_model: str = "claude-haiku-5-5"
    verify_daily_budget_eur: float = 0.3
    auto_enabled: bool
    auto_from_hour: int
    auto_to_hour: int
    auto_interval_min: int
    auto_per_run: int
    auto_min_bubbles: int
    auto_reanalyze: bool
    usd_eur_rate: float
    api_key_configured: bool
    credit_usd: float | None = None
    credit_set_at: datetime | None = None
    credit_warn_usd: float = 5.0
    credit_remaining_usd: float | None = None
    credit_low: bool = False
    credit_exhausted: bool = False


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
    story_max_articles: int | None = Field(None, ge=4, le=2000)
    verify_enabled: bool | None = None
    verify_model: str | None = None
    verify_daily_budget_eur: Decimal | None = Field(None, ge=0, le=5)
    auto_enabled: bool | None = None
    auto_from_hour: int | None = Field(None, ge=0, le=23)
    auto_to_hour: int | None = Field(None, ge=1, le=24)
    auto_interval_min: int | None = None
    auto_per_run: int | None = Field(None, ge=1, le=20)
    auto_min_bubbles: int | None = Field(None, ge=1, le=8)
    auto_reanalyze: bool | None = None
    usd_eur_rate: Decimal | None = Field(None, gt=0)
    credit_usd: Decimal | None = Field(None, ge=0, description="Aktueller Stand laut Console (USD); setzt Zählung neu")
    credit_warn_usd: Decimal | None = Field(None, ge=0)


class ModelInfo(BaseModel):
    id: str
    input_usd_mtok: float
    output_usd_mtok: float
    est_eur_per_analysis: float


_COMPUTED = {"api_key_configured", "credit_remaining_usd", "credit_low"}


async def _out(s: AsyncSession, cfg: LlmSettings) -> LlmSettingsOut:
    cs = await credit_state(s, cfg)
    return LlmSettingsOut(
        **{k: getattr(cfg, k) for k in LlmSettingsOut.model_fields if k not in _COMPUTED},
        api_key_configured=api_key_configured(),
        credit_remaining_usd=float(cs.remaining_usd) if cs.remaining_usd is not None else None,
        credit_low=cs.low,
    )


@router.get("/settings/llm", response_model=LlmSettingsOut)
async def get_llm_settings(s: AsyncSession = Depends(get_session)):
    return await _out(s, await s.get(LlmSettings, 1))


@router.put("/settings/llm", response_model=LlmSettingsOut)
async def update_llm_settings(body: LlmSettingsUpdate, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    data = body.model_dump(exclude_unset=True)
    # App sendet beim Speichern immer alle Felder: Guthaben nur neu setzen, wenn sich der Wert ändert
    if "credit_usd" in data and data["credit_usd"] is not None and cfg.credit_usd is not None and Decimal(data["credit_usd"]) == cfg.credit_usd:
        data.pop("credit_usd")
    if "auto_interval_min" in data and data["auto_interval_min"] not in INTERVALS:
        raise HTTPException(422, f"Intervall muss einer von {INTERVALS} Minuten sein")
    frm, to = data.get("auto_from_hour", cfg.auto_from_hour), data.get("auto_to_hour", cfg.auto_to_hour)
    if frm >= to:
        raise HTTPException(422, "Startzeit muss vor der Endzeit liegen")
    for k, v in data.items():
        if k in ("primary_model", "fallback_model", "verify_model") and v and not v.startswith("claude-"):
            raise HTTPException(400, f"Unbekanntes Modell: {v}")
        setattr(cfg, k, v)
        if k == "credit_usd":
            cfg.credit_set_at = datetime.now(UTC) if v is not None else None
            cfg.credit_exhausted = False
    cfg.updated_at = datetime.now(UTC)
    await s.commit()
    return await _out(s, cfg)


SECTION_LABEL = {
    "neutral_headline": "Überschrift", "summary": "Zusammenfassung", "facts": "Fakten", "claims": "Behauptungen",
    "opinions": "Meinungen", "framing": "Framing je Bubble", "missing_context": "Fehlender Kontext", "title": "Überschrift",
    "overview": "Überblick", "current_state": "Aktueller Stand", "timeline": "Zeitachse", "bubble_views": "Sicht der Bubbles",
    "blindspots": "Blindspots", "open_questions": "Offene Fragen",
    "status_summary": "Aktueller Stand", "changes_since_last": "Neu seit letztem Stand", "confirmed_facts": "Fakten",
    "contested_narratives": "Umstrittene Narrative", "new_timeline_events": "Zeitachse",
}


@router.get("/llm/progress")
async def progress(purpose: Literal["story_analysis", "topic_analysis", "dossier_update"], ref_id: int):
    """Live-Stand des letzten Aufrufs zu einer Story/Themen-Analyse (für die Fortschrittsanzeige, ~1 s aktuell)."""
    from app.llm.progress import latest

    p = await latest(purpose, ref_id)
    if p is None:
        return None
    end = p.finished_at or datetime.now(UTC)
    return {
        "model": p.model,
        "phase": p.phase,
        "status": p.status,
        "section": p.section,
        "section_label": SECTION_LABEL.get(p.section or "", p.section),
        "counts": [{"label": SECTION_LABEL.get(k, k), "count": v} for k, v in (p.counts.items() if isinstance(p.counts, dict) else p.counts)],
        "headline": p.headline,
        "thinking": p.thinking,
        "output_chars": p.output_chars,
        "elapsed_ms": int((end - p.started_at).total_seconds() * 1000),
        "expected_ms": p.expected_ms,
        "started_at": p.started_at,
        "finished_at": p.finished_at,
    }


@router.post("/thinking/translate")
async def translate(kind: Literal["story", "topic"], id: int):
    """Gespeicherten Gedankengang einer Analyse ins Deutsche übersetzen (Haiku, typ. < 1 Cent; Ergebnis wird gespeichert)."""
    from app.llm.translate import translate_thinking

    text_, res = await translate_thinking(kind, id)
    if text_ is None and res is None:
        raise HTTPException(404, "Kein Gedankengang gespeichert")
    if text_ is None:
        raise HTTPException(409, f"Übersetzung nicht möglich: {res.detail}")
    return {"thinking_de": text_, "cost_eur": float(res.cost_eur) if res else 0.0}


@router.get("/llm/auto")
async def auto_status(s: AsyncSession = Depends(get_session)):
    """Stand der automatischen Analysen: heute erledigt, Kontingent, nächster Lauf, aktuelle Kandidaten."""
    from app.llm.analysis import auto_status as status

    return await status(s, await s.get(LlmSettings, 1))


@router.get("/llm/models", response_model=list[ModelInfo])
async def list_models(s: AsyncSession = Depends(get_session)):
    """Wählbare Modelle mit Preis und Kostenschätzung je Story-Analyse (~11,5k Input inkl. Schema, ~3k Output; gemessen 12/2026)."""
    cfg = await s.get(LlmSettings, 1)
    out = []
    for m in DEFAULT_PRICES:
        p = price_for(m, cfg.price_overrides)
        est = Decimal(str((11500 * p.inp + 3000 * p.out) / 1_000_000)) * cfg.usd_eur_rate  # Richtwert; exakt je Story: /analyze/preview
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
    # Gesamtausgaben inkl. der Zwecke mit eigenem Tagesbudget (nur zur Anzeige)
    total = lambda since: select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.ts >= since)  # noqa: E731
    total_day, total_month = await s.scalar(total(day0)), await s.scalar(total(month0))
    calls_today = await s.scalar(select(func.count()).where(LlmUsage.ts >= day0, LlmUsage.status == "ok"))
    cs = await credit_state(s, cfg)
    return {
        "credit": {
            "configured": cs.configured,
            "balance_usd": cs.balance_usd,
            "spent_since_usd": cs.spent_since_usd,
            "remaining_usd": cs.remaining_usd,
            "warn_usd": cs.warn_usd,
            "low": cs.low,
            "exhausted": cs.exhausted,
            "set_at": cfg.credit_set_at,
        },
        "level": st.level,
        "spent_day_eur": st.spent_day,
        "spent_month_eur": st.spent_month,
        "total_day_eur": total_day,
        "total_month_eur": total_month,
        "own_budget_purposes": list(OWN_BUDGET),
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


@router.get("/stories/{story_id}/analyze/preview")
async def analyze_preview(
    story_id: int,
    max_articles: int | None = Query(None, ge=2, le=2000, description="Anzahl auszuwertender Artikel; ohne Angabe Standard aus den Einstellungen"),
    s: AsyncSession = Depends(get_session),
):
    """Kostenangebot je Modell (keine Kosten): Eingabe exakt gezählt, Ausgabe aus bisherigen Aufrufen, Obergrenze."""
    if await s.get(Story, story_id) is None:
        raise HTTPException(404)
    from app.llm.analysis import preview_story

    return await preview_story(story_id, max_articles)


@router.post("/stories/{story_id}/analyze")
async def analyze(
    story_id: int,
    model: str | None = Query(None, description="Modell wählen; ohne Angabe Standardmodell mit Budget-Guard"),
    dry_run: bool = False,
    override_budget: bool = Query(False, description="Budget bewusst überschreiten (Guthaben wird trotzdem geprüft)"),
    max_articles: int | None = Query(None, ge=2, le=2000, description="Anzahl auszuwertender Artikel; ohne Angabe Standard"),
    s: AsyncSession = Depends(get_session),
):
    if await s.get(Story, story_id) is None:
        raise HTTPException(404)
    if model and model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    from app.llm.analysis import analyze_story

    res = await analyze_story(story_id, model=model, dry_run=dry_run, override_budget=override_budget, max_articles=max_articles)
    return {"status": res.status, "model": res.model, "cost_eur": res.cost_eur, "detail": res.detail}


@router.get("/verify/stats")
async def verify_stats(days: int = Query(90, ge=1, le=730), s: AsyncSession = Depends(get_session)):
    """Qualität der Analysen laut Belegprüfung: Quote „belegt“ und Problemarten je Analyse-Modell, Abschnitt und Woche."""
    from app.verify.evidence import stats

    return await stats(s, days)


@router.post("/verify/{kind}/{analysis_id}", status_code=202)
async def verify(
    kind: Literal["story", "topic"], analysis_id: int,
    override_budget: bool = Query(False, description="Tagesbudget der Prüfung bewusst überschreiten (Guthaben wird trotzdem geprüft)"),
    s: AsyncSession = Depends(get_session),
):
    """Belegprüfung einer (älteren) Analyse anstoßen; läuft im Hintergrund (Haiku, ca. 1 Cent)."""
    from app.db.models import StoryAnalysis, TopicAnalysis
    from app.llm.analysis import queue_verification

    model = StoryAnalysis if kind == "story" else TopicAnalysis
    if await s.get(model, analysis_id) is None:
        raise HTTPException(404)
    await queue_verification(kind, analysis_id, override_budget)
    return {"queued": True}
