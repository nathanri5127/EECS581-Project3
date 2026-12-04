from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from extensions import db
from models.transaction import Transaction
from services.projection import project_expenses_and_balance


def tx(day, description, amount):
    return SimpleNamespace(
        date=str(day), description=description,
        amount=amount, category=None
    )


def monthly(description, amount, months=6, day=1, year=2026, start=1):
    return [
        tx(date(year, start + i, day), description, amount)
        for i in range(months)
    ]


def history():
    """Jan-Jun 2026: paycheck, rent, Netflix, plus $60 of random food."""
    rows = (
        monthly("Paycheck", 3000, day=15)
        + monthly("Rent", -1000, day=1)
        + monthly("Netflix", -15, day=10)
    )
    # Different places every month, so none of it looks recurring.
    places = ["Corner Bakery", "Taco Stand", "Pizza Spot", "Deli",
              "Sushi Bar", "Diner"]
    rows += [tx(date(2026, m, 20), place, -60)
             for m, place in enumerate(places, start=1)]
    return rows


def test_projection_starts_the_month_after_the_last_transaction():
    result = project_expenses_and_balance(history())
    labels = [m["label"] for m in result["months"]]
    assert labels == [
        "July 2026", "August 2026", "September 2026",
        "October 2026", "November 2026", "December 2026",
    ]


def test_starting_balance_is_net_of_everything():
    result = project_expenses_and_balance(history())
    # 6 * (3000 - 1000 - 15 - 60)
    assert result["starting_balance"] == 11550.00


def test_recurring_and_other_expenses_are_separated():
    result = project_expenses_and_balance(history())
    names = {i["description"] for i in result["recurring_items"]}
    assert {"Rent", "Netflix"} <= names
    month = result["months"][0]
    assert month["recurring_expenses"] == 1015.00      # rent + netflix
    assert month["other_expenses"] == 60.00            # the restaurants
    assert month["total_expenses"] == 1075.00
    assert month["income"] == 3000.00
    assert month["net"] == 1925.00


def test_balance_rolls_forward():
    result = project_expenses_and_balance(history())
    first, second = result["months"][0], result["months"][1]
    assert first["start_balance"] == result["starting_balance"]
    assert first["end_balance"] == round(first["start_balance"] + 1925, 2)
    assert second["start_balance"] == first["end_balance"]
    assert result["ending_balance"] == result["months"][-1]["end_balance"]
    assert result["ending_balance"] == round(11550 + 6 * 1925, 2)


def test_charge_dates_follow_the_schedule():
    result = project_expenses_and_balance(history())
    july = result["months"][0]["charges"]
    assert [(c["description"], c["date"]) for c in july] == [
        ("Rent", date(2026, 7, 1)),
        ("Netflix", date(2026, 7, 10)),
    ]


def test_yearly_expense_only_lands_in_its_month():
    rows = history() + [
        tx(date(2023, 9, 5), "Gym Annual", -120),
        tx(date(2024, 9, 5), "Gym Annual", -120),
        tx(date(2025, 9, 5), "Gym Annual", -120),
    ]
    result = project_expenses_and_balance(rows)
    by_label = {m["label"]: m for m in result["months"]}
    sept = [c["description"] for c in by_label["September 2026"]["charges"]]
    assert "Gym Annual" in sept
    for label, month in by_label.items():
        if label != "September 2026":
            assert "Gym Annual" not in [
                c["description"] for c in month["charges"]
            ]


def test_cancelled_subscription_is_not_projected():
    rows = history()
    # Hulu: monthly, but last charged long before the data ends.
    rows += [tx(date(2025, m, 12), "Hulu", -12) for m in range(1, 6)]
    result = project_expenses_and_balance(rows)
    assert "Hulu" not in {i["description"] for i in result["recurring_items"]}
    assert "Hulu" in {i["description"] for i in result["ended_items"]}
    assert all(
        "Hulu" not in [c["description"] for c in m["charges"]]
        for m in result["months"]
    )


def test_monthly_income_override():
    result = project_expenses_and_balance(history(), monthly_income=5000)
    assert result["income_is_assumed"] is False
    assert result["months"][0]["income"] == 5000.00
    assert result["months"][0]["net"] == 5000 - 1075


def test_warns_when_balance_goes_negative():
    rows = (
        [tx(date(2026, 1, 15), "Paycheck", 1000)]
        + monthly("Rent", -900, day=1)
        + monthly("Netflix", -20, day=5)
    )
    result = project_expenses_and_balance(rows, months=4)
    assert result["first_negative_label"] is not None
    assert result["lowest_balance"] < 0
    assert result["lowest_balance_label"] == result["months"][-1]["label"]


def test_short_history_is_flagged():
    rows = [tx("2026-10-01", "Paycheck", 2000), tx("2026-10-02", "Rent", -800)]
    result = project_expenses_and_balance(rows)
    assert result["has_data"]
    assert result["short_history"]
    assert result["history_months"] == 1


def test_unreadable_dates_are_skipped_but_counted():
    rows = history() + [tx("NOT A DATE", "junk", -5)]
    result = project_expenses_and_balance(rows)
    assert result["skipped"] == 1
    assert result["has_data"]


def test_no_transactions():
    result = project_expenses_and_balance([])
    assert result["has_data"] is False
    assert result["months"] == []
    assert result["starting_balance"] == 0


def test_month_count_is_configurable_and_validated():
    assert len(project_expenses_and_balance(history(), months=3)["months"]) == 3
    with pytest.raises(ValueError):
        project_expenses_and_balance(history(), months=0)


def test_projection_crosses_year_boundary():
    rows = (
        monthly("Paycheck", 3000, day=15, start=7)
        + monthly("Rent", -1000, day=1, start=7)
    )
    labels = [m["label"] for m in
              project_expenses_and_balance(rows, months=3)["months"]]
    assert labels == ["January 2027", "February 2027", "March 2027"]


# ---- route tests (use the shared fixtures in conftest.py) ---------------

def add_transactions(user, rows):
    for date_value, description, amount in rows:
        db.session.add(Transaction(
            user_id=user.id,
            date=date_value,
            description=description,
            amount=Decimal(str(amount)),
            category=None,
        ))
    db.session.commit()


def test_route_requires_login(client):
    response = client.get("/analysis/projection")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_route_empty_state(client, make_user, login):
    login(make_user("alice"))
    response = client.get("/analysis/projection")
    assert response.status_code == 200
    assert b"No transactions to project yet" in response.data


def test_route_shows_projection(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, [
        (f"2026-{m:02d}-{d:02d}", name, amount)
        for m in range(1, 7)
        for d, name, amount in [
            (15, "Paycheck", 3000),
            (1, "Rent", -1000),
            (10, "Netflix", -15),
        ]
    ])
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert "Expense and Balance Projection" in html
    assert "July 2026" in html
    assert "December 2026" in html
    assert "Scheduled Recurring Charges" in html
    assert "2026-07-01: Rent" in html


def test_route_only_uses_current_users_transactions(client, make_user, login):
    alice = make_user("alice")
    bob = make_user("bob")
    add_transactions(alice, [("2026-10-01", "Paycheck", 1234)])
    add_transactions(bob, [("2026-03-01", "Bonus", 9999)])
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert "November 2026" in html
    assert "9999" not in html


def test_dashboard_links_to_projection(client, make_user, login):
    login(make_user("alice"))
    html = client.get("/dashboard").get_data(as_text=True)
    assert 'href="/analysis/projection"' in html
