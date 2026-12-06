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
    from datetime import UTC, datetime, timedelta

    class A:
        def __init__(self, i, src, teaser=False):
            self.id, self.source_id, self.is_teaser_only = i, src, teaser
            self.published_at = self.fetched_at = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=i)

    # 30 Artikel: 20 links (10 Quellen, je 2 Artikel), 10 rechts (5 Quellen)
    rows = [(A(i, i % 10), "s", "B", "left") for i in range(20)] + [(A(20 + i, 100 + i % 5), "s", "B", "right") for i in range(10)]
    picked = select_articles(rows, 10)
    assert len(picked) == 10
    assert picked[0][0].id == 0  # frühester Artikel ist dabei, Ergebnis chronologisch
    assert [r[0].id for r in picked] == sorted(r[0].id for r in picked)
    assert sum(r[3] == "right" for r in picked) >= 4  # Bubbles reihum, nicht nach Menge
    assert len({r[0].source_id for r in picked}) == 10  # erst verschiedene Quellen
    assert 29 in {r[0].id for r in picked} and 19 in {r[0].id for r in picked}  # neueste je Bubble
    # bei großem Limit werden auch weitere Artikel derselben Quelle genommen
    assert len(select_articles(rows, 25)) == 25
    assert len(select_articles(rows, 60)) == 30
    assert select_articles([], 10) == []


def test_credit_state_allows():
    from app.llm.credit import CreditState

    cs = CreditState(True, Decimal("10"), Decimal("9.5"), Decimal("0.5"), Decimal("1"), False)
    assert cs.allows(Decimal("0.4")) and not cs.allows(Decimal("0.6"))
    assert cs.low  # 0,50 $ <= Warnschwelle 1 $
    assert not CreditState(True, Decimal("10"), Decimal("0"), Decimal("10"), Decimal("1"), True).allows(Decimal("0.01"))  # laut API erschöpft
    assert CreditState(False, None, Decimal("0"), None, Decimal("5"), False).allows(Decimal("100"))  # nicht eingetragen -> keine Sperre


def test_haiku_long_context_tier():
    p = price_for("claude-haiku-5-5")
    short = cost_usd(p, 100_000, 0)
    long = cost_usd(p, 100_001, 0)
    assert abs(short - 0.01) < 1e-9 and long > 4 * short


def test_topic_balanced_selection_limits():
    from datetime import UTC, datetime

    from app.llm.topics import DEPTHS, balanced_selection

    class A:
        def __init__(self, i, src):
            self.id, self.source_id, self.is_teaser_only = i, src, False
            self.published_at = self.fetched_at = datetime(2026, 12, 1 + i % 5, tzinfo=UTC)

    # 40 Artikel aus 4 Quellen, alle in Bubble "x", plus 3 aus Bubble "y"
    found = [(A(i, i % 4), "s", "X", "x", 0.9 - i * 0.001) for i in range(40)] + [(A(100 + i, 50 + i), "s", "Y", "y", 0.81) for i in range(3)]
    sel = balanced_selection(found, DEPTHS["kompakt"])
    assert len(sel) <= 12
    assert sum(1 for r in sel if r[3] == "y") == 3  # kleine Bubble kommt voll zum Zug
    from collections import Counter

    assert max(Counter(r[0].source_id for r in sel).values()) <= DEPTHS["kompakt"].per_source
