"""
Tests for Req 26 - Emergency Fund Recommendation Calculator
(TC-FUND-1, TC-FUND-2 and the other acceptance criteria).
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from extensions import db
from models.transaction import Transaction
from services.emergency_fund import (
    emergency_fund_target,
    months_to_goal,
    parse_money,
    parse_months,
    plan_emergency_fund,
)


def tx(day, description, amount, category=None):
    return SimpleNamespace(date=day, description=description,
                           amount=Decimal(str(amount)), category=category)


def moderate_history():
    """Jan-Apr 2026: income 1000/2000/1000/2000 (score 67, Moderate),
    expenses $2,000 every month."""
    rows = []
    for m, pay in zip(range(1, 5), [1000, 2000, 1000, 2000]):
        rows.append(tx(f"2026-{m:02d}-15", "Client payment", pay, "Income"))
        rows.append(tx(f"2026-{m:02d}-01", "Apartments Rent", -2000, "Rent"))
    return rows


def stable_history():
    """Jan-Mar 2026: $3,000 income and $1,000 expenses every month."""
    rows = []
    for m in range(1, 4):
        rows.append(tx(f"2026-{m:02d}-15", "Paycheck", 3000, "Income"))
        rows.append(tx(f"2026-{m:02d}-01", "Apartments Rent", -1000, "Rent"))
    return rows


# ---- calculations ------------------------------------------------------------

def test_months_to_goal_example():
    # TC-FUND-2: $3,000 saved, $500 a month, $12,000 target -> 18 months
    assert months_to_goal(12000, 3000, 500) == 18


def test_months_to_goal_rounds_up():
    assert months_to_goal(12000, 3000, 499.99) == 19
    assert months_to_goal(1000, 0, 300) == 4


def test_months_to_goal_when_reached():
    assert months_to_goal(12000, 12000, 500) == 0
    assert months_to_goal(12000, 15000, 0) == 0


def test_months_to_goal_needs_positive_saving():
    with pytest.raises(ValueError):
        months_to_goal(12000, 3000, 0)


@pytest.mark.parametrize("raw, value", [
    ("3000", 3000.0), ("$3,000.50", 3000.5), ("0", 0.0), (" 12 ", 12.0)])
def test_parse_money_accepts(raw, value):
    assert parse_money(raw, "current savings") == (value, None)


@pytest.mark.parametrize("raw, message", [
    ("", "Enter your current savings."),
    ("   ", "Enter your current savings."),
    (None, "Enter your current savings."),
    ("-5", "Current savings can't be negative."),
    ("abc", "Current savings must be a number, like 1250.00."),
    ("inf", "Current savings must be a number, like 1250.00."),
])
def test_parse_money_rejects(raw, message):
    assert parse_money(raw, "current savings") == (None, message)


def test_parse_months():
    assert parse_months("", 6) == (6, None)
    assert parse_months("9", 6) == (9, None)
    for bad in ("0", "25", "2.5", "x"):
        months, error = parse_months(bad, 6)
        assert months == 6 and error


# ---- the page's plan ---------------------------------------------------------

def test_target_is_expenses_times_recommended_months():
    # Criterion 1 and TC-FUND-1: $2,000 a month, Moderate -> $12,000
    plan = plan_emergency_fund(moderate_history())
    assert plan["stability"]["label"] == "Moderate"
    assert plan["average_monthly_expenses"] == 2000
    assert plan["recommended_months"] == 6
    assert plan["target"] == 12000
    assert plan["target"] == emergency_fund_target(2000, "Moderate")["target"]


def test_stable_income_recommends_three_months():
    plan = plan_emergency_fund(stable_history())
    assert plan["stability"]["label"] == "Stable"
    assert plan["target"] == 3000


def test_example_shows_eighteen_months():
    plan = plan_emergency_fund(
        moderate_history(), {"savings": "3000", "monthly_saving": "500"})
    assert plan["errors"] == {}
    assert plan["months_to_goal"] == 18
    assert plan["remaining"] == 9000
    assert not plan["goal_reached"]


def test_changing_months_changes_target():
    plan = plan_emergency_fund(moderate_history(), {"months": "3"})
    assert plan["months"] == 3
    assert plan["months_is_custom"]
    assert plan["target"] == 6000


def test_savings_at_target_is_goal_reached():
    for savings in ("12000", "20000"):
        plan = plan_emergency_fund(
            moderate_history(), {"savings": savings, "monthly_saving": ""})
        assert plan["goal_reached"]
        assert plan["months_to_goal"] == 0
        assert plan["errors"] == {}


@pytest.mark.parametrize("savings, message", [
    ("", "Enter your current savings."),
    ("-100", "Current savings can't be negative."),
])
def test_bad_savings_is_rejected(savings, message):
    plan = plan_emergency_fund(
        moderate_history(), {"savings": savings, "monthly_saving": "500"})
    assert plan["errors"] == {"savings": message}
    assert plan["months_to_goal"] is None
    assert not plan["goal_reached"]


def test_zero_monthly_saving_is_rejected():
    plan = plan_emergency_fund(
        moderate_history(), {"savings": "100", "monthly_saving": "0"})
    assert "monthly_saving" in plan["errors"]
    assert plan["months_to_goal"] is None


def test_nothing_is_rejected_before_the_form_is_used():
    plan = plan_emergency_fund(moderate_history(), {})
    assert not plan["submitted"]
    assert plan["errors"] == {}
    assert plan["target"] == 12000


def test_not_enough_history():
    plan = plan_emergency_fund(moderate_history()[:4])  # 2 months
    assert plan["has_data"] and not plan["enough_history"]
    assert plan["target"] is None


# ---- route tests (use the shared fixtures in conftest.py) ---------------------

URL = "/analysis/emergency-fund"


def add_transactions(user, rows):
    for row in rows:
        db.session.add(Transaction(
            user_id=user.id, date=row.date, description=row.description,
            amount=row.amount, category=row.category,
        ))
    db.session.commit()


def test_page_requires_login(client):
    response = client.get(URL)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_nav_bar_links_to_the_page(client, make_user, login):
    login(make_user("alice"))
    html = client.get("/dashboard").get_data(as_text=True)
    assert f'href="{URL}"' in html
    assert "Emergency Fund" in html


def test_page_shows_target(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, moderate_history())
    login(alice)

    html = client.get(URL).get_data(as_text=True)

    assert "$12,000.00" in html
    assert "Moderate" in html
    assert "Enter your current savings and how much" in html


def test_page_shows_eighteen_months(client, make_user, login):
    # TC-FUND-2
    alice = make_user("alice")
    add_transactions(alice, moderate_history())
    login(alice)

    html = client.get(
        URL + "?months=6&savings=3000&monthly_saving=500"
    ).get_data(as_text=True)

    assert 'class="fund-result fund-progress"' in html
    assert "18 months" in html
    assert "to reach $12,000.00" in html


def test_page_months_box_updates_target(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, moderate_history())
    login(alice)

    html = client.get(URL + "?months=9").get_data(as_text=True)

    assert "$18,000.00" in html
    assert "Use recommended" in html
    # The live update script is on the page (criterion 4).
    assert 'addEventListener("input", update)' in html


def test_page_goal_reached(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, moderate_history())
    login(alice)

    html = client.get(
        URL + "?savings=12000&monthly_saving=500"
    ).get_data(as_text=True)

    assert 'class="fund-result fund-reached"' in html
    assert "Goal reached" in html
    assert 'class="fund-result fund-progress"' not in html


@pytest.mark.parametrize("savings, message", [
    ("", "Enter your current savings."),
    ("-50", "Current savings can&#39;t be negative."),
])
def test_page_rejects_bad_savings(client, make_user, login, savings, message):
    alice = make_user("alice")
    add_transactions(alice, moderate_history())
    login(alice)

    html = client.get(
        URL + f"?savings={savings}&monthly_saving=500"
    ).get_data(as_text=True)

    assert message in html
    assert 'class="fund-result fund-progress"' not in html
    assert 'class="fund-result fund-reached"' not in html


def test_page_short_history(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, moderate_history()[:4])
    login(alice)

    html = client.get(URL).get_data(as_text=True)

    assert "At least 3 months of transactions are" in html
    assert "Recommended Fund" not in html


def test_page_only_uses_current_users_data(client, make_user, login):
    alice = make_user("alice")
    bob = make_user("bob")
    add_transactions(alice, moderate_history())
    add_transactions(bob, [tx("2026-02-03", "Huge bill", -98765, "Shopping")])
    login(alice)

    html = client.get(URL).get_data(as_text=True)

    assert "$12,000.00" in html
    assert "98,765" not in html
