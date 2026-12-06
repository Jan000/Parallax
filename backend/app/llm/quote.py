"""Kostenangebot vor einem LLM-Aufruf, je Modell.

- Eingabe: exakt über die kostenlose Token-Counting-API (je Modell, inkl. Ausgabeschema).
- Ausgabe: lässt sich vorab nicht kennen. Erwartungswert = Median der echten Ausgabe-Tokens der letzten
  gleichartigen Aufrufe (gleicher Zweck, gleiches Modell, ggf. gleicher Umfang); ohne Historie ein Startwert.
- Obergrenze: max_tokens begrenzt die Ausgabe hart → Eingabe + max_tokens ergibt garantierte Höchstkosten.
"""

import asyncio
from dataclasses import asdict, dataclass
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings
from app.llm.client import count_input_tokens, estimate_usd, rough_input_tokens

HISTORY_N = 20


@dataclass
class Quote:
    model: str
    input_tokens: int
    input_exact: bool
    expected_output_tokens: int
    output_from_history: bool
    max_output_tokens: int
    expected_eur: float
    expected_usd: float
    max_eur: float
    max_usd: float

    def dict(self) -> dict:
        return asdict(self)


async def expected_output(s: AsyncSession, purpose: str, model: str, depth: str | None, default: int) -> tuple[int, bool]:
    if purpose == "topic_analysis" and depth:
        sql = """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY tokens_out) FROM (
                   SELECT u.tokens_out FROM llm_usage u JOIN topic_analyses t ON t.id = u.ref_id
                   WHERE u.purpose = 'topic_analysis' AND u.status = 'ok' AND coalesce(u.served_model, u.model) = :m AND t.depth = :d
                   ORDER BY u.ts DESC LIMIT :n) x"""
        params = {"m": model, "d": depth, "n": HISTORY_N}
    else:
        sql = """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY tokens_out) FROM (
                   SELECT tokens_out FROM llm_usage
                   WHERE purpose = :p AND status = 'ok' AND coalesce(served_model, model) = :m
                   ORDER BY ts DESC LIMIT :n) x"""
        params = {"p": purpose, "m": model, "n": HISTORY_N}
    med = (await s.execute(text(sql), params)).scalar()
    return (int(med), True) if med else (default, False)


async def quote_models(
    s: AsyncSession,
    cfg: LlmSettings,
    models: list[str],
    *,
    system: str,
    user: str,
    schema: type[BaseModel],
    purpose: str,
    default_output: int,
    max_tokens: int,
    depth: str | None = None,
) -> list[Quote]:
    counts = await asyncio.gather(*(count_input_tokens(m, system, user, schema) for m in models))
    rough = rough_input_tokens(system, user)
    rate = cfg.usd_eur_rate
    out: list[Quote] = []
    for m, exact in zip(models, counts):
        tin = exact or rough
        exp_out, hist = await expected_output(s, purpose, m, depth, default_output)
        exp_out = min(exp_out, max_tokens)
        e_usd = estimate_usd(cfg, m, tin, exp_out)
        x_usd = estimate_usd(cfg, m, tin, max_tokens)
        q = Decimal("0.0001")
        out.append(
            Quote(
                model=m,
                input_tokens=tin,
                input_exact=exact is not None,
                expected_output_tokens=exp_out,
                output_from_history=hist,
                max_output_tokens=max_tokens,
                expected_eur=float((e_usd * rate).quantize(q)),
                expected_usd=float(e_usd.quantize(q)),
                max_eur=float((x_usd * rate).quantize(q)),
                max_usd=float(x_usd.quantize(q)),
            )
        )
    return out
