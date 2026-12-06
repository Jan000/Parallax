"""Anthropic-Guthaben. Anthropic bietet (Stand 12/2026) keinen API-Endpunkt für das Restguthaben einzelner
Console-Konten; der Nutzer trägt den Stand aus der Console ein, der Server zieht jeden protokollierten Aufruf ab.
Meldet die API "credit balance is too low", wird das Guthaben als erschöpft markiert, bis ein neuer Stand eingetragen wird.
"""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings, LlmUsage

CREDIT_ERROR_MARKER = "credit balance is too low"


@dataclass
class CreditState:
    configured: bool
    balance_usd: Decimal | None  # eingetragener Stand
    spent_since_usd: Decimal
    remaining_usd: Decimal | None
    warn_usd: Decimal
    exhausted: bool

    @property
    def low(self) -> bool:
        return self.configured and (self.exhausted or (self.remaining_usd is not None and self.remaining_usd <= self.warn_usd))

    def allows(self, est_usd: Decimal) -> bool:
        if not self.configured:
            return not self.exhausted
        return not self.exhausted and self.remaining_usd is not None and est_usd <= self.remaining_usd


async def credit_state(s: AsyncSession, cfg: LlmSettings) -> CreditState:
    if cfg.credit_usd is None or cfg.credit_set_at is None:
        return CreditState(False, None, Decimal(0), None, cfg.credit_warn_usd, cfg.credit_exhausted)
    spent = Decimal(await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_usd), 0)).where(LlmUsage.ts >= cfg.credit_set_at)))
    remaining = max(Decimal(0), cfg.credit_usd - spent)
    return CreditState(True, cfg.credit_usd, spent, remaining, cfg.credit_warn_usd, cfg.credit_exhausted)
