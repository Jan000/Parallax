from decimal import Decimal

from app.db.models import LlmSettings
from app.llm.analysis import Fact, _map_refs, select_articles
from app.llm.budget import BudgetState, choose_model
from app.llm.pricing import cost_usd, price_for


def cfg(**kw) -> LlmSettings:
    base = dict(enabled=True, primary_model="claude-opus-5-5", fallback_model="claude-sonnet-5-5", warn_pct=80, daily_budget_eur=Decimal("0.10"), monthly_budget_eur=Decimal("2"))
    return LlmSettings(**(base | kw))


def state(day: str, month: str = "0") -> BudgetState:
    return BudgetState(Decimal(day), Decimal(month), Decimal("0.10"), Decimal("2"), 80)


EST = {"claude-opus-5-5": Decimal("0.05"), "claude-sonnet-5-5": Decimal("0.02")}


def test_budget_levels_and_fallback():
    assert choose_model(cfg(), state("0"), EST) == ("claude-opus-5-5", "ok")
    # Primärmodell passt nicht mehr ins Restbudget -> Fallback
    assert choose_model(cfg(), state("0.06"), EST)[0] == "claude-sonnet-5-5"
    # Warnschwelle (80 %) -> Fallback
    assert choose_model(cfg(), state("0.08"), EST)[0] == "claude-sonnet-5-5"
    # Hard-Cap Tag und Monat
    assert choose_model(cfg(), state("0.10"), EST) == (None, "Budget erschöpft")
    assert choose_model(cfg(), state("0", "2.0"), EST)[0] is None
    # selbst Fallback zu teuer
    assert choose_model(cfg(), state("0.085"), {"claude-sonnet-5-5": Decimal("0.02")})[0] is None
    assert choose_model(cfg(enabled=False), state("0"), EST)[0] is None


def test_cost():
    p = price_for("claude-sonnet-5-5")
    assert abs(cost_usd(p, 1_000_000, 100_000) - 3.0) < 1e-9
    assert price_for("claude-haiku-5-5", {"claude-haiku-5-5": {"in": 1.0, "out": 5.0}}).inp == 1.0
    assert price_for("unknown-model") is None


def test_ref_mapping_drops_unknown_ids():
    out = _map_refs([Fact(text="x", refs=["A1", "A9"])], {"A1": 101})
    assert out == [{"text": "x", "article_ids": [101]}]


def test_select_articles_balanced():
    class A:
        def __init__(self, i, src, teaser=False):
            from datetime import UTC, datetime

            self.id, self.source_id, self.is_teaser_only = i, src, teaser
            self.published_at = self.fetched_at = datetime(2026, 12, 6, tzinfo=UTC)

    rows = [(A(i, i), "s", "B", "left" if i < 8 else "right") for i in range(12)]
    picked = select_articles(rows)
    assert len(picked) <= 10
    assert {r[3] for r in picked} == {"left", "right"}
    assert len({r[0].source_id for r in picked}) == len(picked)
