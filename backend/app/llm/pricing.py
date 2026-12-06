"""Preise je Modell (USD pro 1 Mio. Tokens) und Kostenberechnung.

Standardwerte: Anthropic-Listenpreise (Stand 11/2026). Abweichungen lassen sich ohne Code-Änderung
über llm_settings.price_overrides setzen: {"<model>": {"in": .., "out": .., "cache_read": .., "cache_write": ..}}
"""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Price:
    inp: float
    out: float
    cache_read: float
    cache_write: float  # 5-Minuten-Cache: 1,25 × Input
    # optionaler Langkontext-Tarif (Haiku 5.5: ab 100K Prompt-Tokens teurer)
    long_threshold: int | None = None
    long_inp: float | None = None
    long_out: float | None = None


def _p(inp: float, out: float, cache_read: float | None = None, long: tuple[int, float, float] | None = None) -> Price:
    lt, li, lo = long or (None, None, None)
    return Price(inp, out, cache_read if cache_read is not None else inp * 0.1, inp * 1.25, lt, li, lo)


DEFAULT_PRICES: dict[str, Price] = {
    "claude-opus-5-5": _p(4.00, 20.00, 0.20),
    "claude-sonnet-5-5": _p(2.00, 10.00, 0.10),
    "claude-haiku-5-5": _p(0.10, 0.50, long=(100_000, 0.50, 2.50)),
    "claude-fable-5-2": _p(8.00, 40.00, 0.20),
}

# Modelle, die serverseitige Refusal-Fallbacks (fallbacks="default") unterstützen
SERVER_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}

KNOWN_MODELS = list(DEFAULT_PRICES)


def price_for(model: str, overrides: dict | None = None) -> Price | None:
    o = (overrides or {}).get(model)
    if o:
        base = DEFAULT_PRICES.get(model) or _p(o["in"], o["out"])
        return Price(
            o.get("in", base.inp), o.get("out", base.out), o.get("cache_read", base.cache_read), o.get("cache_write", base.cache_write),
            base.long_threshold, base.long_inp, base.long_out,
        )
    return DEFAULT_PRICES.get(model)


def cost_usd(price: Price, tokens_in: int, tokens_out: int, cache_read: int = 0, cache_write: int = 0) -> float:
    inp, out, cr, cw = price.inp, price.out, price.cache_read, price.cache_write
    if price.long_threshold and tokens_in + cache_read + cache_write > price.long_threshold:
        factor = price.long_inp / price.inp
        inp, out, cr, cw = price.long_inp, price.long_out, cr * factor, cw * factor
    return (tokens_in * inp + tokens_out * out + cache_read * cr + cache_write * cw) / 1_000_000


def to_eur(usd: float, rate: Decimal) -> Decimal:
    return (Decimal(str(usd)) * rate).quantize(Decimal("0.000001"))
