"""Strukturierte Claude-Aufrufe mit Guthaben-/Budget-Prüfung und lückenlosem Verbrauchsprotokoll (llm_usage).

- Modell kommt aus llm_settings (primär/Fallback) bzw. wird bei manuellen Analysen explizit gewählt.
- Ausgabe per Structured Outputs gegen ein Pydantic-Schema validiert.
- Opus/Sonnet 5.5: serverseitiger Refusal-Fallback (fallbacks="default").
- Vor jedem Aufruf: Guthaben muss die Schätzung decken (immer); Budget wird je nach Modus geprüft.
"""

import logging
import os
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, TypeVar

import anthropic
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings, LlmUsage
from app.llm.budget import budget_state, choose_model
from app.llm.credit import CREDIT_ERROR_MARKER, credit_state
from app.llm.pricing import SERVER_FALLBACK_MODELS, cost_usd, price_for, to_eur

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

EXPECTED_OUTPUT_TOKENS = 4000  # Story-Analyse inkl. Thinking; nur für die Vorab-Schätzung
# Fallback-Schätzung ohne Token-Zählung (gemessen 12/2026, Tokenizer der 5.x-Modelle, deutscher Text)
CHARS_PER_TOKEN = 2.0
SCHEMA_OVERHEAD_TOKENS = 1800  # Structured Outputs: das JSON-Schema wird als Input mitberechnet

_client: anthropic.AsyncAnthropic | None = None


def get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(timeout=900.0, max_retries=2)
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


def estimate_usd(cfg: LlmSettings, model: str, input_tokens: int, output_tokens: int) -> Decimal:
    price = price_for(model, cfg.price_overrides)
    return Decimal(str(cost_usd(price, input_tokens, output_tokens))) if price else Decimal(0)


def estimate_eur(cfg: LlmSettings, model: str, prompt_chars: int, output_tokens: int = EXPECTED_OUTPUT_TOKENS) -> Decimal:
    tokens = int(prompt_chars / CHARS_PER_TOKEN) + SCHEMA_OVERHEAD_TOKENS
    return (estimate_usd(cfg, model, tokens, output_tokens) * cfg.usd_eur_rate).quantize(Decimal("0.000001"))


def rough_input_tokens(system: str, user: str) -> int:
    return int((len(system) + len(user)) / CHARS_PER_TOKEN) + SCHEMA_OVERHEAD_TOKENS


async def count_input_tokens(model: str, system: str, user: str, schema: type[BaseModel] | None = None) -> int | None:
    """Exakte Input-Tokenzahl inkl. Ausgabeschema über die (kostenlose) Token-Counting-API; None ohne Key/bei Fehler."""
    if not api_key_configured():
        return None
    kwargs: dict = dict(model=model, system=system, messages=[{"role": "user", "content": user}])
    if schema is not None:
        try:
            from anthropic.lib._parse._transform import to_json_output_format  # dieselbe Umwandlung wie parse()

            kwargs["output_config"] = {"format": to_json_output_format(schema)}
        except ImportError:
            pass
    try:
        res = await get_client().beta.messages.count_tokens(**kwargs)
        n = res.input_tokens
        return n if "output_config" in kwargs or schema is None else n + SCHEMA_OVERHEAD_TOKENS
    except anthropic.APIError as e:
        log.info("count_tokens fehlgeschlagen: %s", e)
        return None


async def _blocked(s: AsyncSession, model: str, purpose: str, ref_id: int | None, reason: str) -> CallResult:
    row = LlmUsage(model=model or "-", purpose=purpose, ref_id=ref_id, status="blocked", detail=reason)
    s.add(row)
    await s.flush()
    return CallResult("blocked", None, detail=reason, usage_id=row.id)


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
    effort: str | None = None,
    expected_output_tokens: int = EXPECTED_OUTPUT_TOKENS,
    budget_mode: Literal["auto", "enforce", "ignore"] = "auto",
) -> CallResult[T]:
    """budget_mode: auto = Modellwahl per Budget-Guard (Hintergrundjobs); enforce = gewähltes Modell, Budget-Cap gilt;
    ignore = gewähltes Modell, nur das Guthaben wird geprüft (bewusst bestätigte manuelle Analysen)."""
    exact = None if dry_run else await count_input_tokens(model or cfg.primary_model, system, user, schema)
    in_tokens = exact or rough_input_tokens(system, user)
    state = await budget_state(s, cfg)

    if model is None:
        candidates = {m: estimate_usd(cfg, m, in_tokens, expected_output_tokens) * cfg.usd_eur_rate for m in (cfg.primary_model, cfg.fallback_model) if m}
        model, reason = choose_model(cfg, state, candidates)
        if model is None:
            return await _blocked(s, cfg.primary_model, purpose, ref_id, reason)
    elif budget_mode != "ignore" and not dry_run:
        rest = min(state.daily_budget - state.spent_day, state.monthly_budget - state.spent_month)
        if state.level == "blocked" or estimate_usd(cfg, model, in_tokens, expected_output_tokens) * cfg.usd_eur_rate > rest:
            return await _blocked(s, model, purpose, ref_id, "Budget erschöpft bzw. Schätzung übersteigt Restbudget")

    est_usd = estimate_usd(cfg, model, in_tokens, expected_output_tokens)
    # Guthaben gegen die garantierte Obergrenze prüfen (Ausgabe ist durch max_tokens hart begrenzt)
    max_usd = estimate_usd(cfg, model, in_tokens, max_tokens)
    credit = await credit_state(s, cfg)
    if not dry_run and not credit.allows(max_usd):
        why = "Anthropic-Guthaben erschöpft" if credit.exhausted else f"Restguthaben {credit.remaining_usd:.2f} $ reicht nicht (höchstens {max_usd:.2f} $)"
        return await _blocked(s, model, purpose, ref_id, why)

    if dry_run or not api_key_configured():
        est = (est_usd * cfg.usd_eur_rate).quantize(Decimal("0.001"))
        detail = f"~{in_tokens} Input-Tokens, ca. {est} €".replace(".", ",") + ("" if dry_run else " (kein API-Key gesetzt)")
        row = LlmUsage(model=model, purpose=purpose, ref_id=ref_id, status="dry_run", detail=detail, tokens_in=in_tokens)
        s.add(row)
        await s.flush()
        return CallResult("dry_run", model, detail=detail, usage_id=row.id)

    kwargs: dict = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
        output_config={"effort": effort or cfg.effort},
        # kein cache_control: jeder Prompt ist einmalig (andere Artikel), ein Cache-Schreibvorgang
        # kostet 1,25 × Input und würde nie wieder gelesen
    )
    if model in SERVER_FALLBACK_MODELS:
        kwargs |= dict(betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    t0 = time.monotonic()
    row = LlmUsage(model=model, purpose=purpose, ref_id=ref_id, status="error")
    try:
        if max_tokens > 16000:
            # große Ausgaben streamen, damit keine HTTP-Timeouts entstehen
            async with get_client().beta.messages.stream(**kwargs) as stream:
                resp = await stream.get_final_message()
        else:
            resp = await get_client().beta.messages.parse(**kwargs)
    except anthropic.APIStatusError as e:
        row.detail = f"HTTP {e.status_code}: {e.message}"[:500]
        if CREDIT_ERROR_MARKER in str(e.message).lower():
            cfg.credit_exhausted = True
            row.detail = "Anthropic-Guthaben aufgebraucht (laut API)"
    except anthropic.APIConnectionError as e:
        row.detail = f"Verbindungsfehler: {e}"[:500]
    else:
        u = resp.usage
        served = resp.model or model
        price = price_for(served, cfg.price_overrides) or price_for(model, cfg.price_overrides)
        cr, cw = u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
        row.served_model = served
        row.tokens_in, row.tokens_out, row.cache_read_tokens, row.cache_write_tokens = u.input_tokens, u.output_tokens, cr, cw
        usd = cost_usd(price, u.input_tokens, u.output_tokens, cr, cw) if price else 0.0
        row.cost_usd = Decimal(str(usd)).quantize(Decimal("0.000001"))
        row.cost_eur = to_eur(usd, cfg.usd_eur_rate)
        parsed = getattr(resp, "parsed_output", None)
        if resp.stop_reason == "refusal":
            cat = getattr(resp.stop_details, "category", None) if resp.stop_details else None
            row.status, row.detail = "refused", f"Abgelehnt (Kategorie: {cat})"
        elif resp.stop_reason == "max_tokens":
            row.status, row.detail = "truncated", "max_tokens erreicht"
        elif parsed is None:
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
    return CallResult("ok", row.served_model, parsed=parsed, cost_eur=row.cost_eur, detail=row.detail, usage_id=row.id)
