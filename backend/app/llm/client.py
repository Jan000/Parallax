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
from app.llm.progress import Tracker, salvage_json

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
    partial: dict | None = None  # bei truncated: geretteter, vollständiger Teil der JSON-Ausgabe
    thinking: str | None = None  # Zusammenfassung des Denkprozesses (display="summarized")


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


IMAGE_TOKENS = 450  # Schätzung je Bild mit ~512 px Kantenlänge


def _content(user: str, cache_prefix: str | None, images: list[bytes] | None):
    if not cache_prefix and not images:
        return user
    import base64

    blocks: list[dict] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b).decode()}}
                          for b in images or []]
    if cache_prefix:
        blocks.append({"type": "text", "text": cache_prefix, "cache_control": {"type": "ephemeral"}})
    blocks.append({"type": "text", "text": user})
    return blocks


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
    cache_prefix: str | None = None,
    images: list[bytes] | None = None,
) -> CallResult[T]:
    """budget_mode: auto = Modellwahl per Budget-Guard (Hintergrundjobs); enforce = gewähltes Modell, Budget-Cap gilt;
    ignore = gewähltes Modell, nur das Guthaben wird geprüft (bewusst bestätigte manuelle Analysen).
    cache_prefix: gemeinsamer Anfang der Nutzernachricht, der in mehreren Aufrufen gleich bleibt (z. B. Quelltexte der
    Belegprüfung über mehrere Blöcke) – wird mit cache_control markiert; Folgeaufrufe lesen ihn für 0,1 × Eingabepreis.
    Kostenschätzungen rechnen konservativ mit vollem Preis.
    images: JPEG-Bilder, die vor dem Text mitgeschickt werden (z. B. Bildauswahl im Creator-Modus); Schätzung je Bild
    IMAGE_TOKENS."""
    full_user = (cache_prefix + "\n\n" + user) if cache_prefix else user
    exact = None if dry_run or images else await count_input_tokens(model or cfg.primary_model, system, full_user, schema)
    in_tokens = (exact or rough_input_tokens(system, full_user)) + IMAGE_TOKENS * len(images or [])
    state = await budget_state(s, cfg)
    if budget_mode == "ignore" and model is None:
        model = cfg.primary_model  # bewusst bestätigt: Standardmodell ohne Budget-Guard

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
        messages=[{"role": "user", "content": _content(user, cache_prefix, images)}],
        output_format=schema,
        output_config={"effort": effort or cfg.effort},
        # Zusammenfassung des Denkprozesses mitstreamen (Fortschrittsanzeige); kostet nichts extra –
        # Thinking-Tokens werden unabhängig von display abgerechnet
        thinking={"type": "adaptive", "display": "summarized"},
        # cache_control nur mit cache_prefix: sonst ist jeder Prompt einmalig (andere Artikel), ein Cache-Schreibvorgang
        # kostet 1,25 × Input und würde nie wieder gelesen
    )
    if model in SERVER_FALLBACK_MODELS:
        kwargs |= dict(betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    t0 = time.monotonic()
    row = LlmUsage(model=model, purpose=purpose, ref_id=ref_id, status="error")
    tracker = Tracker(purpose, ref_id, model)
    await tracker.start()
    resp = None
    req_id = None
    seen_in = seen_out = 0  # vom Stream gemeldete Tokens – für die Abrechnung, falls der Aufruf mittendrin scheitert
    try:
        # immer streamen: Live-Fortschritt (Denk-Zusammenfassung, bereits geschriebene Abschnitte), keine HTTP-Timeouts
        async with get_client().beta.messages.stream(**kwargs) as stream:
            async for event in stream:
                if event.type == "message_start":
                    seen_in = event.message.usage.input_tokens or 0
                elif event.type == "message_delta" and getattr(event, "usage", None):
                    seen_out = event.usage.output_tokens or seen_out
                elif event.type == "content_block_delta":
                    d = event.delta
                    if d.type == "thinking_delta":
                        await tracker.on_thinking(d.thinking)
                    elif d.type == "text_delta":
                        await tracker.on_text(d.text)
            resp = await stream.get_final_message()
            req_id = getattr(stream, "request_id", None)
    except anthropic.APIStatusError as e:
        row.detail = f"HTTP {e.status_code}: {e.message}"[:500]
        if CREDIT_ERROR_MARKER in str(e.message).lower():
            cfg.credit_exhausted = True
            row.detail = "Anthropic-Guthaben aufgebraucht (laut API)"
    except anthropic.APIConnectionError as e:
        row.detail = f"Verbindungsfehler: {e}"[:500]
    except Exception as e:  # z. B. Fehler beim Auswerten der Antwort – trotzdem protokollieren und abrechnen
        log.exception("LLM-Aufruf %s fehlgeschlagen", purpose)
        row.detail = f"Fehler: {type(e).__name__}: {e}"[:500]
    if resp is None:
        if seen_in:
            # Abbruch nach Beginn der Generierung: Anthropic berechnet die bereits erzeugten Tokens.
            # Ausgabe: zuletzt gemeldeter Stand, sonst grob aus den gestreamten Zeichen geschätzt.
            out_est = seen_out or int((len(tracker.text) + len(tracker.thinking)) / 3)
            price = price_for(model, cfg.price_overrides)
            usd = cost_usd(price, seen_in, out_est) if price else 0.0
            row.tokens_in, row.tokens_out = seen_in, out_est
            row.cost_usd = Decimal(str(usd)).quantize(Decimal("0.000001"))
            row.cost_eur = to_eur(usd, cfg.usd_eur_rate)
            row.detail = (row.detail or "Abbruch") + " · bereits erzeugte Tokens berechnet" + ("" if seen_out else " (Ausgabe geschätzt)")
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
        try:
            parsed = getattr(resp, "parsed_output", None)
            if resp.stop_reason == "refusal":
                cat = getattr(resp.stop_details, "category", None) if resp.stop_details else None
                row.status, row.detail = "refused", f"Abgelehnt (Kategorie: {cat})"
            elif resp.stop_reason == "max_tokens":
                thinking_only = not tracker.text
                row.status = "truncated"
                row.detail = (
                    f"Ausgabegrenze ({max_tokens} Tokens) erreicht"
                    + (" – vollständig im Denkprozess verbraucht" if thinking_only else f" nach {len(tracker.text)} Zeichen Antwort")
                )
            elif parsed is None:
                row.status, row.detail = "error", "Antwort nicht parsebar"
            else:
                row.status = "ok"
                if served != model:
                    row.detail = f"Refusal-Fallback: beantwortet von {served}"
            row.detail = row.detail or f"request_id={req_id or getattr(resp, '_request_id', None)}"
        except Exception as e:  # Auswertung darf nie die Abrechnung verhindern
            log.exception("Auswertung der LLM-Antwort fehlgeschlagen")
            parsed = None
            row.status, row.detail = "error", f"Auswertung fehlgeschlagen: {type(e).__name__}: {e}"[:500]

    row.duration_ms = int((time.monotonic() - t0) * 1000)
    s.add(row)
    await s.flush()
    await tracker.finish(row.status)
    if row.status != "ok":
        log.warning("LLM %s %s: %s", purpose, row.status, row.detail)
        partial = salvage_json(tracker.text) if row.status == "truncated" else None
        return CallResult(
            row.status, model, cost_eur=row.cost_eur, detail=row.detail, usage_id=row.id, partial=partial, thinking=tracker.thinking.strip() or None
        )
    return CallResult(
        "ok", row.served_model, parsed=parsed, cost_eur=row.cost_eur, detail=row.detail, usage_id=row.id, thinking=tracker.thinking.strip() or None
    )
