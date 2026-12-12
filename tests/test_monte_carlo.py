from decimal import Decimal

import numpy as np
import pytest

from services.monte_carlo import MIN_HISTORY_MONTHS, forecast_months


def month(income, expenses):
    return {"income": Decimal(str(income)), "expenses": Decimal(str(expenses))}


def test_not_enough_history_returns_none():
    history = [month(100, 50)] * (MIN_HISTORY_MONTHS - 1)
    assert forecast_months(history) is None
    assert forecast_months([]) is None


@pytest.mark.parametrize("kwargs", [{"months": 0}, {"n": 0}])
def test_rejects_non_positive_arguments(kwargs):
    with pytest.raises(ValueError):
        forecast_months([month(100, 50)] * 3, **kwargs)


def test_identical_surplus_months_are_deterministic():
    result = forecast_months([month(3000, 2000)] * 4)
    assert result["negative_month_probability"] == 0
    # 6 months x $1000 net every time
    assert result["typical_total"] == 6000
    assert result["bad_case_total"] == 6000
    assert result["good_case_total"] == 6000


def test_always_deficit_history():
    result = forecast_months([month(1000, 1500)] * 3)
    assert result["negative_month_probability"] == 1
    assert result["typical_total"] == -3000


def test_break_even_month_is_not_negative():
    result = forecast_months([month(500, 500)] * 3)
    assert result["negative_month_probability"] == 0
    assert result["typical_total"] == 0


def test_negative_month_probability_matches_theory():
    # Income is always 100; expenses are 50 or 150 with equal chance, so
    # each month is negative with p = 0.5 and at least one of 6 months is
    # negative with p = 1 - 0.5**6 = 0.984375.
    history = [month(100, 50), month(100, 150), month(100, 50), month(100, 150)]
    result = forecast_months(history, n=10_000)
    assert result["negative_month_probability"] == pytest.approx(0.984375, abs=0.01)


def test_percentiles_ordered_and_within_bounds():
    history = [month(3000, 2500), month(2000, 2600), month(4000, 1800)]
    result = forecast_months(history)

    assert (
        result["bad_case_total"]
        <= result["typical_total"]
        <= result["good_case_total"]
    )
    # Totals can't go beyond 6 x (lowest income - highest expenses) or
    # 6 x (highest income - lowest expenses).
    assert result["bad_case_total"] >= 6 * (2000 - 2600)
    assert result["good_case_total"] <= 6 * (4000 - 1800)


def test_income_and_expenses_resampled_independently():
    # If months were replayed as (income, expenses) pairs, net would always
    # be 0. Drawing them separately allows negative months.
    history = [month(100, 100), month(200, 200), month(300, 300)]
    result = forecast_months(history)
    assert 0 < result["negative_month_probability"] < 1


def test_same_seed_gives_same_result():
    history = [month(3000, 2500), month(2000, 2600), month(4000, 1800)]
    assert forecast_months(history, seed=1) == forecast_months(history, seed=1)


def test_reports_run_settings():
    result = forecast_months([month(100, 50)] * 5, months=4, n=500)
    assert result["months"] == 4
    assert result["simulations"] == 500
    assert result["history_months"] == 5


# ---- Req 19.1: Simulate Future Income Scenarios ---------------------------

from services.monte_carlo import simulate_scenarios


def test_simulated_income_only_uses_past_months():
    """Req 19.1 #1: every simulated income is one of the real past incomes."""
    history = [month(800, 500), month(1200, 700), month(3000, 900)]
    income, expenses = simulate_scenarios(history, months=6, n=2_000)

    assert income.shape == (2_000, 6)
    assert set(income.flatten()) <= {800.0, 1200.0, 3000.0}
    # With 12,000 draws, every past month should be picked at least once.
    assert set(income.flatten()) == {800.0, 1200.0, 3000.0}
    # Req 19.2 #1: same rule for expenses.
    assert set(expenses.flatten()) == {500.0, 700.0, 900.0}


def test_constant_income_is_the_same_in_every_simulation():
    """Req 19.1 #2: same income every month -> same income every simulation."""
    history = [month(2500, 400), month(2500, 900), month(2500, 1500)]
    income, _ = simulate_scenarios(history, months=6, n=1_000)

    assert (income == 2500.0).all()


def test_zero_income_months_can_be_drawn():
    """Req 19.1 #3: slow months with $0 income are part of the forecast."""
    history = [month(0, 600), month(2000, 600), month(2000, 600)]
    income, _ = simulate_scenarios(history, months=6, n=1_000)

    assert (income == 0.0).any()
    # About 1 in 3 draws should be the $0 month.
    assert 0.25 < (income == 0.0).mean() < 0.42
    # Several slow months in a row can happen too.
    assert ((income[:, 0] == 0) & (income[:, 1] == 0)).any()


def test_forecast_matches_the_simulated_scenarios():
    """The forecast is built from exactly these draws (same seed)."""
    history = [month(800, 500), month(1200, 700), month(3000, 900)]
    income, expenses = simulate_scenarios(history, months=6, n=500, seed=3)
    result = forecast_months(history, months=6, n=500, seed=3)

    total = (income - expenses).sum(axis=1)
    assert result["typical_total"] == round(float(np.median(total)), 2)


def test_simulate_scenarios_rejects_bad_input():
    with pytest.raises(ValueError):
        simulate_scenarios([], months=6, n=10)
    with pytest.raises(ValueError):
        simulate_scenarios([month(1, 1)] * 3, months=0, n=10)


# ---- Req 25: shortage probability ----------------------------------------
# added by Claude Opus 5.5 on 12/12/26, verified by Aidan
def test_no_shortage_numbers_without_a_starting_balance():
    result = forecast_months([month(1000, 1500)] * 3)
    assert result["shortage_probability"] is None
    assert result["shortage_by_month"] is None


def test_shortage_counts_months_below_zero_not_at_zero():
    # Start at $1000 and lose $500 a month: $500, $0, -$500, ...
    result = forecast_months([month(1000, 1500)] * 3, starting_balance=1000)
    assert result["shortage_by_month"] == [0, 0, 1, 1, 1, 1]
    assert result["shortage_probability"] == 1


def test_no_shortage_when_balance_stays_positive():
    result = forecast_months([month(1000, 1500)] * 3, starting_balance=3000)
    assert result["shortage_probability"] == 0


def test_shortage_probability_matches_theory():
    # From $0 the balance moves +50 or -50 with equal chance each month. It
    # stays at or above $0 for all 6 months with p = C(6,3) / 2**6 = 0.3125.
    history = [month(100, 50), month(100, 150), month(100, 50), month(100, 150)]
    result = forecast_months(history, starting_balance=0)
    assert result["shortage_probability"] == pytest.approx(0.6875, abs=0.01)


def test_higher_starting_balance_lowers_shortage_probability():
    history = [month(3000, 2500), month(800, 2600), month(4000, 1800),
               month(0, 1200)]
    low = forecast_months(history, starting_balance=500)
    high = forecast_months(history, starting_balance=3000)
    assert high["shortage_probability"] < low["shortage_probability"]
