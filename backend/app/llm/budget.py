"""Budget-Schutz: Tages-/Monatsverbrauch ermitteln und Modell wählen (primär → Fallback → gesperrt)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmSettings, LlmUsage

TZ = ZoneInfo("Europe/Berlin")

# Zwecke mit eigenem Tagesbudget (Assistent, Themen-Gruppierung, Briefings, Belegprüfung) zählen nicht gegen das
# allgemeine Tages-/Monatsbudget – sonst sperrt z. B. ein teurer Chat-Tag die automatischen Analysen für den Rest des Monats.
OWN_BUDGET = ("chat", "story_grouping", "briefing", "verification", "cluster_judge")


@dataclass
class BudgetState:
    spent_day: Decimal
    spent_month: Decimal
    daily_budget: Decimal
    monthly_budget: Decimal
    warn_pct: int

    @property
    def day_pct(self) -> float:
        return float(self.spent_day / self.daily_budget * 100) if self.daily_budget > 0 else 100.0

    @property
    def month_pct(self) -> float:
        return float(self.spent_month / self.monthly_budget * 100) if self.monthly_budget > 0 else 100.0

    @property
    def level(self) -> str:
        """ok | warn | blocked"""
        pct = max(self.day_pct, self.month_pct)
        if pct >= 100:
            return "blocked"
        if pct >= self.warn_pct:
            return "warn"
        return "ok"


def period_starts(now: datetime | None = None) -> tuple[datetime, datetime]:
    local = (now or datetime.now(UTC)).astimezone(TZ)
    day = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return day.astimezone(UTC), day.replace(day=1).astimezone(UTC)


async def budget_state(s: AsyncSession, cfg: LlmSettings) -> BudgetState:
    day0, month0 = period_starts()
    spent = lambda since: select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(  # noqa: E731
        LlmUsage.ts >= since, LlmUsage.purpose.not_in(OWN_BUDGET)
    )
    return BudgetState(
        spent_day=Decimal(await s.scalar(spent(day0))),
        spent_month=Decimal(await s.scalar(spent(month0))),
        daily_budget=cfg.daily_budget_eur,
        monthly_budget=cfg.monthly_budget_eur,
        warn_pct=cfg.warn_pct,
    )


def choose_model(cfg: LlmSettings, state: BudgetState, estimated_eur: dict[str, Decimal]) -> tuple[str | None, str]:
    """Wählt das Modell für den nächsten Aufruf → (Modell oder None, Begründung).

    ok      → Primärmodell (falls dessen Schätzung nicht mehr ins Restbudget passt: Fallback)
    warn    → Fallback-Modell (ohne Fallback: Primärmodell)
    blocked → kein Aufruf; Basisfunktionen laufen ohne LLM weiter
    """
    if not cfg.enabled:
        return None, "LLM deaktiviert"
    if not cfg.primary_model:
        return None, "kein Modell konfiguriert"
    if state.level == "blocked":
        return None, "Budget erschöpft"
    fallback = cfg.fallback_model or None
    if state.level == "warn":
        candidates, reason = [fallback or cfg.primary_model], "Warnschwelle erreicht"
    else:
        candidates, reason = [m for m in (cfg.primary_model, fallback) if m], "ok"
    rest = min(state.daily_budget - state.spent_day, state.monthly_budget - state.spent_month)
    for m in candidates:
        if estimated_eur.get(m, Decimal(0)) <= rest:
            return m, reason if m == candidates[0] else "Restbudget knapp → Fallback"
    return None, "geschätzte Kosten übersteigen Restbudget"
