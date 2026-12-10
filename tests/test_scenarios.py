from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from extensions import db
from models.transaction import Transaction
from services.projection import project_expenses_and_balance
from services.scenarios import FALLBACK_SWING, plan_scenarios


def tx(day, description, amount):
    return SimpleNamespace(
        date=str(day), description=description, amount=amount, category=None
    )


def varied_history(months=6):
    """Rent and Netflix are recurring; income and food change every month."""
    rows = []
    places = ["Corner Bakery", "Taco Stand", "Pizza Spot", "Deli",
              "Sushi Bar", "Diner", "Burger Hut", "Noodle House"]
    incomes = [2800, 3000, 3400, 2600, 3200, 3000, 3100, 2900]
    food = [40, 80, 60, 150, 50, 70, 90, 30]
    for i in range(months):
        m = i + 1
        rows += [
            tx(date(2026, m, 1), "Rent", -1000),
            tx(date(2026, m, 10), "Netflix", -15),
            tx(date(2026, m, 15), "Paycheck", incomes[i]),
            tx(date(2026, m, 20), places[i], -food[i]),
        ]
    return rows


def by_key(plan):
    return {s["key"]: s for s in plan["scenarios"]}


def test_three_scenarios_in_order():
    plan = plan_scenarios(varied_history())
    assert [s["key"] for s in plan["scenarios"]] == ["best", "average", "worst"]
    assert plan["basis"] == "history"


def test_best_is_above_average_above_worst():
    s = by_key(plan_scenarios(varied_history()))
    assert s["best"]["ending_balance"] > s["average"]["ending_balance"]
    assert s["average"]["ending_balance"] > s["worst"]["ending_balance"]
    assert s["best"]["income"] > s["average"]["income"] > s["worst"]["income"]
    assert (s["best"]["other_spending"] < s["average"]["other_spending"]
            < s["worst"]["other_spending"])


def test_average_case_matches_the_projection_page():
    plan = by_key(plan_scenarios(varied_history()))
    projection = project_expenses_and_balance(varied_history())
    assert plan["average"]["ending_balance"] == projection["ending_balance"]
    assert plan["average"]["months"] == projection["months"]


def test_recurring_bills_are_identical_in_every_case():
    s = by_key(plan_scenarios(varied_history()))
    assert (s["best"]["recurring_monthly"] == s["average"]["recurring_monthly"]
            == s["worst"]["recurring_monthly"] == 1015.0)


def test_best_and_worst_use_percentiles_of_real_months():
    s = by_key(plan_scenarios(varied_history()))
    # Incomes 2800..3400 over 6 months: 90th/10th percentile.
    assert s["best"]["income"] == pytest.approx(3300.0)
    assert s["worst"]["income"] == pytest.approx(2700.0)
    # Food 40, 80, 60, 150, 50, 70: 10th pct is 45, 90th pct is 115.
    assert s["best"]["other_spending"] == pytest.approx(45.0)
    assert s["worst"]["other_spending"] == pytest.approx(115.0)


def test_short_history_falls_back_to_ten_percent():
    plan = plan_scenarios(varied_history(months=2))
    s = by_key(plan)
    assert plan["short_history"] is True
    assert plan["basis"] == "swing"
    avg = s["average"]
    assert s["best"]["income"] == pytest.approx(
        avg["income"] * (1 + FALLBACK_SWING), abs=0.01)
    assert s["worst"]["other_spending"] == pytest.approx(
        avg["other_spending"] * (1 + FALLBACK_SWING), abs=0.01)


def test_steady_history_gives_identical_cases():
    rows = []
    places = ["A Cafe", "B Deli", "C Grill", "D Diner", "E Pub", "F Bar"]
    for i in range(6):
        rows += [tx(date(2026, i + 1, 15), "Paycheck", 3000),
                 tx(date(2026, i + 1, 20), places[i], -60)]
    s = by_key(plan_scenarios(rows))
    assert (s["best"]["ending_balance"] == s["average"]["ending_balance"]
            == s["worst"]["ending_balance"])


def test_custom_starting_balance_applies_to_all_cases():
    plan = plan_scenarios(varied_history(), starting_balance=500)
    assert plan["starting_balance"] == 500
    assert plan["starting_balance_is_custom"] is True
    default = plan_scenarios(varied_history())
    for custom, normal in zip(plan["scenarios"], default["scenarios"]):
        assert custom["ending_balance"] == pytest.approx(
            normal["ending_balance"] - default["starting_balance"] + 500,
            abs=0.01)


def test_no_data():
    plan = plan_scenarios([])
    assert plan["has_data"] is False
    assert plan["scenarios"] == []
    assert plan["chart"] is None


def test_chart_has_a_line_per_scenario_with_a_point_per_month():
    plan = plan_scenarios(varied_history())
    lines = plan["chart"]["lines"]
    assert [l["key"] for l in lines] == ["best", "average", "worst"]
    assert all(len(l["points"]) == 6 for l in lines)
    assert plan["chart"]["x_labels"][0]["label"] == "Now"
    assert len(plan["chart"]["x_labels"]) == 7


def test_worst_case_can_run_out_of_money():
    rows = [tx(date(2026, m, 15), "Paycheck", 1000 if m % 2 else 0.01)
            for m in range(1, 7)]
    places = ["A Cafe", "B Deli", "C Grill", "D Diner", "E Pub", "F Bar"]
    rows += [tx(date(2026, m, 20), places[m - 1], -900) for m in range(1, 7)]
    s = by_key(plan_scenarios(rows, months=12))
    assert s["worst"]["first_negative_label"] is not None


# --- route ---------------------------------------------------------------

def add_transactions(user, rows):
    for r in rows:
        db.session.add(Transaction(
            user_id=user.id, date=str(r.date), description=r.description,
            amount=Decimal(str(r.amount)), category=None,
        ))
    db.session.commit()


def test_route_requires_login(client):
    response = client.get("/analysis/scenarios")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_route_empty_state(client, make_user, login):
    login(make_user("alice"))
    response = client.get("/analysis/scenarios")
    assert response.status_code == 200
    assert b"No transactions to plan with yet" in response.data


def test_route_shows_three_scenarios(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, varied_history())
    login(alice)
    html = client.get("/analysis/scenarios").get_data(as_text=True)
    assert "Scenario Planner" in html
    for label in ("Best Case", "Average Case", "Worst Case"):
        assert label in html
    assert "<svg" in html
    assert "July 2026" in html


def test_route_honors_starting_balance_and_bad_input(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, varied_history())
    login(alice)
    html = client.get("/analysis/scenarios?starting_balance=$1,000").get_data(as_text=True)
    assert 'value="1000.00"' in html
    bad = client.get("/analysis/scenarios?starting_balance=abc").get_data(as_text=True)
    assert "must be a number" in bad


def test_route_only_uses_the_logged_in_users_data(client, make_user, login):
    alice, bob = make_user("alice"), make_user("bob")
    add_transactions(alice, varied_history())
    login(bob)
    html = client.get("/analysis/scenarios").get_data(as_text=True)
    assert "No transactions to plan with yet" in html


def test_projection_baseline_override_leaves_recurring_alone():
    base = project_expenses_and_balance(varied_history())
    over = project_expenses_and_balance(
        varied_history(), baseline_monthly_expenses=500)
    assert over["baseline_monthly_expenses"] == 500
    assert over["months"][0]["other_expenses"] == 500
    assert (over["months"][0]["recurring_expenses"]
            == base["months"][0]["recurring_expenses"])
