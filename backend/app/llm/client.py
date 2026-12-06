"""Strukturierte Claude-Aufrufe mit Budget-Guard und lückenlosem Verbrauchsprotokoll (llm_usage).

- Modell kommt aus llm_settings (primär/Fallback), nie hart codiert.
- Ausgabe per Structured Outputs gegen ein Pydantic-Schema validiert.
- Opus/Sonnet 5.5: serverseitiger Refusal-Fallback (fallbacks="default") – lehnt das Modell aus
  Sicherheitsgründen ab, beantwortet ein anderes Modell im selben Aufruf.
"""

import logging
import os
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import TypeVar

import anthropic
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings, LlmUsage
from app.llm.budget import budget_state, choose_model
from app.llm.pricing import SERVER_FALLBACK_MODELS, cost_usd, price_for, to_eur

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

EXPECTED_OUTPUT_TOKENS = 4000  # inkl. Thinking; nur für die Vorab-Schätzung
CHARS_PER_TOKEN = 3.2  # konservativ für Deutsch

_client: anthropic.AsyncAnthropic | None = None


def get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(timeout=300.0, max_retries=2)
    return _client


def api_key_configured() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


@dataclass
class CallResult[R]:
    status: str  # ok | refused | truncated | error | blocked | dry_run
    model: str | None
    parsed: R | None = None
    cost_eur: Decimal = Decimal(0)
    detail: str | None = None
    usage_id: int | None = None


def estimate_eur(cfg: LlmSettings, model: str, prompt_chars: int) -> Decimal:
    price = price_for(model, cfg.price_overrides)
    if price is None:
        return Decimal(0)
    return to_eur(cost_usd(price, int(prompt_chars / CHARS_PER_TOKEN), EXPECTED_OUTPUT_TOKENS), cfg.usd_eur_rate)


async def structured_call(
    s: AsyncSession,
    cfg: LlmSettings,
    *,
    system: str,
    user: str,
    schema: type[T],
    purpose: str,
    ref_id: int | None = None,
    model: str | None = None,
    dry_run: bool = False,
    max_tokens: int = 16000,
) -> CallResult[T]:
    prompt_chars = len(system) + len(user)
    state = await budget_state(s, cfg)
    if model is None:
        candidates = {m: estimate_eur(cfg, m, prompt_chars) for m in (cfg.primary_model, cfg.fallback_model) if m}
        model, reason = choose_model(cfg, state, candidates)
    else:
        # Auch ein explizit gewähltes Modell (manueller Test) unterliegt dem Hard-Cap
        rest = min(state.daily_budget - state.spent_day, state.monthly_budget - state.spent_month)
        if not dry_run and (state.level == "blocked" or estimate_eur(cfg, model, prompt_chars) > rest):
            model, reason = None, "Budget erschöpft bzw. Schätzung übersteigt Restbudget"
    if model is None:
        row = LlmUsage(model=cfg.primary_model or "-", purpose=purpose, ref_id=ref_id, status="blocked", detail=reason)
        s.add(row)
        await s.flush()
        return CallResult("blocked", None, detail=reason, usage_id=row.id)

    if dry_run or not api_key_configured():
        est = estimate_eur(cfg, model, prompt_chars)
        detail = f"~{int(prompt_chars / CHARS_PER_TOKEN)} Input-Tokens, ca. {est:.3f} €".replace(".", ",") + ("" if dry_run else " (kein API-Key gesetzt)")
        row = LlmUsage(model=model, purpose=purpose, ref_id=ref_id, status="dry_run", detail=detail, tokens_in=int(prompt_chars / CHARS_PER_TOKEN))
        s.add(row)
        await s.flush()
        return CallResult("dry_run", model, detail=detail, usage_id=row.id)

    kwargs: dict = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
        output_config={"effort": cfg.effort},
        cache_control={"type": "ephemeral"},
    )
    if model in SERVER_FALLBACK_MODELS:
        kwargs |= dict(betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    t0 = time.monotonic()
    row = LlmUsage(model=model, purpose=purpose, ref_id=ref_id, status="error")
    try:
        resp = await get_client().beta.messages.parse(**kwargs)
    except anthropic.APIStatusError as e:
        row.detail = f"HTTP {e.status_code}: {e.message}"[:500]
    except anthropic.APIConnectionError as e:
        row.detail = f"Verbindungsfehler: {e}"[:500]
    else:
        u = resp.usage
        served = resp.model or model
        price = price_for(served, cfg.price_overrides) or price_for(model, cfg.price_overrides)
        cr, cw = u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
        row.served_model = served
        row.tokens_in, row.tokens_out, row.cache_read_tokens, row.cache_write_tokens = u.input_tokens, u.output_tokens, cr, cw
        row.cost_eur = to_eur(cost_usd(price, u.input_tokens, u.output_tokens, cr, cw), cfg.usd_eur_rate) if price else Decimal(0)
        if resp.stop_reason == "refusal":
            cat = getattr(resp.stop_details, "category", None) if resp.stop_details else None
            row.status, row.detail = "refused", f"Abgelehnt (Kategorie: {cat})"
        elif resp.stop_reason == "max_tokens":
            row.status, row.detail = "truncated", "max_tokens erreicht"
        elif resp.parsed_output is None:
            row.status, row.detail = "error", "Antwort nicht parsebar"
        else:
            row.status = "ok"
            if served != model:
                row.detail = f"Refusal-Fallback: beantwortet von {served}"
        row.detail = row.detail or f"request_id={resp._request_id}"
    row.duration_ms = int((time.monotonic() - t0) * 1000)
    s.add(row)
    await s.flush()
    if row.status != "ok":
        log.warning("LLM %s %s: %s", purpose, row.status, row.detail)
        return CallResult(row.status, model, cost_eur=row.cost_eur, detail=row.detail, usage_id=row.id)
    return CallResult("ok", row.served_model, parsed=resp.parsed_output, cost_eur=row.cost_eur, detail=row.detail, usage_id=row.id)
