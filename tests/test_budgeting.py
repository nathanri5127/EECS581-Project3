"""
Tests for Req 27 - Forecast-Based Budgeting Recommendations.

Covers TC-BUD-1 (spending over the limit lists cuts that cover the gap)
and TC-BUD-2 (recurring bills are never suggested as cuts), plus the
rest of the acceptance criteria.

Programmer: Dillon Figueredo, with Claude Opus 5.5
Date created: 12/13/2026
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest

from extensions import db
from models.transaction import Transaction
from services.budgeting import (
    MAX_SUGGESTIONS,
    bad_case_income,
    recommend_budget,
    suggest_cuts,
)
from services.monthly_analysis import analyze_monthly

# Different store names every month, so everyday spending is never
# mistaken for a recurring bill.
STORES = {
    "Dining": ["Taco Stand", "Pizza Spot", "Deli", "Sushi Bar", "Diner", "Burger Hut"],
    "Shopping": ["Best Buy", "Etsy", "Old Navy", "Nike", "Kohls", "Ebay"],
    "Gas": ["QuikTrip", "Shell", "Exxon", "Mobil", "Chevron", "Caseys"],
    "Groceries": ["Aldi", "Costco", "Hy-Vee", "Kroger", "Target", "Walmart"],
}


def tx(day, description, amount, category):
    return SimpleNamespace(
        date=str(day), description=description, amount=amount,
        category=category,
    )


def history(income=3000, flexible=None, months=6, incomes=None):
    """Rent and Netflix every month (recurring) plus flexible spending.

    Default flexible spending per month: Dining 1200, Shopping 700,
    Gas 585, Groceries 500. With rent and Netflix that's $4,000 a month
    against $3,000 of income, so the gap is $1,000.
    """
    if flexible is None:
        flexible = {"Dining": 1200, "Shopping": 700, "Gas": 585, "Groceries": 500}
    rows = []
    for i in range(months):
        m = i + 1
        pay = incomes[i] if incomes else income
        rows += [
            tx(date(2026, m, 1), "Rent", -1000, "Rent"),
            tx(date(2026, m, 10), "Netflix", -15, "Subscriptions"),
            tx(date(2026, m, 15), "Paycheck", pay, "Income"),
        ]
        for category, amount in flexible.items():
            rows.append(
                tx(date(2026, m, 20), STORES[category][i], -amount, category)
            )
    return rows


# ---- spending limit ------------------------------------------------------

def test_limit_is_bad_case_income_from_the_simulation():
    incomes = [2800, 3000, 3400, 2600, 3200, 3000]
    rows = history(incomes=incomes)
    budget = recommend_budget(rows)
    expected = bad_case_income(analyze_monthly(rows)["months"])
    assert budget["spending_limit"] == expected
    # A slow month: below the typical month, never below the worst real one.
    assert min(incomes) <= budget["spending_limit"] < np.median(incomes)


def test_steady_income_limit_equals_that_income():
    assert recommend_budget(history(income=3000))["spending_limit"] == 3000.0


# ---- TC-BUD-1: over the limit --------------------------------------------

def test_over_limit_shows_the_gap():
    budget = recommend_budget(history())
    assert budget["average_expenses"] == 4000.0
    assert budget["on_track"] is False
    assert budget["gap"] == 1000.0


def test_cuts_cover_the_gap_largest_first():
    budget = recommend_budget(history())
    cuts = [(s["category"], s["cut"]) for s in budget["suggestions"]]
    # Half of Dining, then half of Shopping, then the rest from Gas.
    assert cuts == [("Dining", 600.0), ("Shopping", 350.0), ("Gas", 50.0)]
    assert budget["suggested_total"] == budget["gap"]
    assert budget["fully_covered"] is True
    assert budget["uncovered"] == 0.0


def test_never_more_than_three_categories():
    big_gap = history(income=1000)
    budget = recommend_budget(big_gap)
    assert len(budget["suggestions"]) <= MAX_SUGGESTIONS == 3
    assert [s["category"] for s in budget["suggestions"]] == [
        "Dining", "Shopping", "Gas"
    ]


def test_gap_too_big_for_flexible_spending_reports_the_rest():
    # $1,000 income against $4,000 spending: the $3,000 gap is more than
    # the top 3 categories (1200 + 700 + 585 = 2485) can give.
    budget = recommend_budget(history(income=1000))
    assert budget["gap"] == 3000.0
    assert budget["suggested_total"] == 2485.0
    assert budget["fully_covered"] is False
    assert budget["uncovered"] == 515.0
    for s in budget["suggestions"]:
        assert s["new_monthly"] == 0.0


def test_suggested_cuts_add_up_exactly_in_cents():
    categories = [
        {"category": "Dining", "monthly": 333.33},
        {"category": "Shopping", "monthly": 222.22},
    ]
    cuts = suggest_cuts(categories, 400.01)
    assert sum(round(c["cut"] * 100) for c in cuts) == 40001
    for c in cuts:
        assert c["cut"] <= c["monthly"]


# ---- TC-BUD-2: recurring bills are never cuts ----------------------------

def test_recurring_bills_are_never_suggested():
    budget = recommend_budget(history(income=500))
    suggested = {s["category"] for s in budget["suggestions"]}
    assert "Rent" not in suggested
    assert "Subscriptions" not in suggested
    bills = {b["description"] for b in budget["recurring_bills"]}
    assert {"Rent", "Netflix"} <= bills


def test_big_recurring_bill_in_a_flexible_category_is_not_cut():
    # An $1,800 gym membership every month is the biggest expense and is
    # filed under Shopping, but it's a recurring bill, so it stays.
    rows = history()
    for m in range(1, 7):
        rows.append(tx(date(2026, m, 5), "Gym Membership", -1800, "Shopping"))
    budget = recommend_budget(rows)
    flexible = {c["category"]: c["monthly"] for c in budget["flexible"]}
    assert flexible["Shopping"] == 700.0      # gym not counted
    for s in budget["suggestions"]:
        assert s["monthly"] < 1800


def test_rent_category_is_never_cut_even_if_not_detected_as_recurring():
    # Rent paid to a different landlord name each month isn't detected
    # as recurring, but the Rent category is still fixed.
    rows = []
    landlords = ["Oak Apts", "Pine Apts", "Elm Apts", "Ash Apts", "Fir Apts", "Bay Apts"]
    for i in range(6):
        rows += [
            tx(date(2026, i + 1, 15), "Paycheck", 1000, "Income"),
            tx(date(2026, i + 1, 2), landlords[i], -1500, "Rent"),
            tx(date(2026, i + 1, 20), STORES["Dining"][i], -100, "Dining"),
        ]
    budget = recommend_budget(rows)
    assert [s["category"] for s in budget["suggestions"]] == ["Dining"]


# ---- on track ------------------------------------------------------------

def test_under_the_limit_is_on_track():
    budget = recommend_budget(history(income=5000))
    assert budget["on_track"] is True
    assert budget["gap"] == 0.0
    assert budget["suggestions"] == []


def test_exactly_at_the_limit_is_on_track():
    assert recommend_budget(history(income=4000))["on_track"] is True


# ---- Req 12.1: category changes update the suggestions --------------------

def test_changing_a_category_changes_the_suggestions():
    rows = history()
    before = [s["category"] for s in recommend_budget(rows)["suggestions"]]
    # Re-file every Gas purchase as Dining.
    for t in rows:
        if t.category == "Gas":
            t.category = "Dining"
    after = recommend_budget(rows)
    assert before == ["Dining", "Shopping", "Gas"]
    assert [s["category"] for s in after["suggestions"]] == ["Dining", "Shopping"]
    assert after["suggestions"][0]["monthly"] == 1785.0


def test_uncategorized_spending_is_not_cut_but_is_reported():
    rows = history()
    for t in rows:
        if t.category == "Dining":
            t.category = None   # stored as no category
    budget = recommend_budget(rows)
    assert "Uncategorized" not in {s["category"] for s in budget["suggestions"]}
    assert budget["uncategorized_monthly"] == 1200.0


# ---- not enough data -----------------------------------------------------

def test_short_history_gives_no_recommendation():
    budget = recommend_budget(history(months=2))
    assert budget["has_data"] is True
    assert budget["enough_history"] is False
    assert budget["spending_limit"] is None
    assert budget["suggestions"] == []


def test_no_data():
    budget = recommend_budget([])
    assert budget["has_data"] is False
    assert budget["spending_limit"] is None


# ---- page ----------------------------------------------------------------

def add_rows(user, rows):
    added = []
    for t in rows:
        row = Transaction(
            user_id=user.id, date=t.date, description=t.description,
            amount=Decimal(str(t.amount)), category=t.category,
        )
        db.session.add(row)
        added.append(row)
    db.session.commit()
    return added


def test_page_requires_login(client):
    response = client.get("/analysis/budget")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_page_shows_limit_gap_and_cuts(client, make_user, login):
    alice = make_user("alice")
    add_rows(alice, history())
    login(alice)
    html = client.get("/analysis/budget").get_data(as_text=True)
    assert "$3,000.00" in html             # limit
    assert "$4,000.00" in html             # average spending
    assert "$1,000.00 a month over your limit" in html
    assert "-$600.00" in html and "-$350.00" in html and "-$50.00" in html
    assert "These cuts cover the full $1,000.00 gap." in html
    assert "Netflix" in html               # listed under recurring bills


def test_page_on_track(client, make_user, login):
    alice = make_user("alice")
    add_rows(alice, history(income=5000))
    login(alice)
    html = client.get("/analysis/budget").get_data(as_text=True)
    assert "Your current budget is on track." in html
    assert "Where to Cut" not in html


def test_page_short_history(client, make_user, login):
    alice = make_user("alice")
    add_rows(alice, history(months=2))
    login(alice)
    html = client.get("/analysis/budget").get_data(as_text=True)
    assert "At least 3 months of transactions are" in html


def test_page_only_uses_current_users_data(client, make_user, login):
    alice = make_user("alice")
    bob = make_user("bob")
    add_rows(alice, history(income=5000))
    add_rows(bob, history(income=500))
    login(alice)
    html = client.get("/analysis/budget").get_data(as_text=True)
    assert "Your current budget is on track." in html


def test_category_change_on_dashboard_updates_the_page(client, make_user, login):
    alice = make_user("alice")
    rows = add_rows(alice, history())
    login(alice)
    assert "Gas" in client.get("/analysis/budget").get_data(as_text=True)
    for row in rows:
        if row.category == "Gas":
            client.post(f"/transactions/{row.id}/category",
                        data={"category": "Dining"})
    html = client.get("/analysis/budget").get_data(as_text=True)
    assert "$1,785.00" in html             # Dining now includes the old Gas
    assert "<td>Gas</td>" not in html
