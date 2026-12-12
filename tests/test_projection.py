from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from extensions import db
from models.transaction import Transaction
from services.monte_carlo import forecast_months
from services.monthly_analysis import analyze_monthly
from services.projection import (
    add_confidence_intervals,
    add_shortage_warning,
    project_expenses_and_balance,
)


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


# ---- Req 21: forecast confidence intervals (TC-MC-8) --------------------

def with_ranges(rows, months=6):
    """Projection plus the 80% range, the same way the route builds it."""
    projection = project_expenses_and_balance(rows, months=months)
    forecast = forecast_months(
        analyze_monthly(rows)["months"], months=months
    )
    return add_confidence_intervals(projection, forecast)


def varied_history():
    """Jan-Jun 2026 with income and spending that change every month."""
    pay = [800, 3200, 1500, 0, 2600, 1200]
    spend = [900, 1400, 700, 1100, 2000, 600]
    rows = []
    for i, (p, s) in enumerate(zip(pay, spend), start=1):
        if p:
            rows.append(tx(date(2026, i, 15), "Client payment", p))
        rows.append(tx(date(2026, i, 20), f"Store {i}", -s))
    return rows


def test_each_month_shows_its_80_percent_range():
    result = with_ranges(varied_history())
    for m in result["months"]:
        assert {"balance_low", "balance_typical", "balance_high"} <= m.keys()
    assert result["confidence"]["level"] == 80
    assert result["confidence"]["in_ten"] == 8


def test_low_typical_high_are_in_order():
    result = with_ranges(varied_history())
    for m in result["months"]:
        assert m["balance_low"] <= m["balance_typical"] <= m["balance_high"]
    # With income that varies, the range really is a range.
    last = result["months"][-1]
    assert last["balance_low"] < last["balance_high"]


def test_summary_uses_last_month_and_matches_table():
    result = with_ranges(varied_history())
    last = result["months"][-1]
    c = result["confidence"]
    assert c["label"] == last["label"] == "December 2026"
    assert (c["low"], c["typical"], c["high"]) == (
        last["balance_low"], last["balance_typical"], last["balance_high"]
    )
    assert c["summary"] == (
        f"In 8 out of 10 simulations, your balance in December 2026 is "
        f"between ${last['balance_low']:.2f} and ${last['balance_high']:.2f}."
    ).replace("$-", "-$")


def test_constant_months_give_a_single_balance():
    # Every month is +3000 - 1075, so every simulated future is the same.
    result = with_ranges(history())
    for m in result["months"]:
        assert m["balance_low"] == m["balance_typical"] == m["balance_high"]
        assert m["balance_typical"] == m["end_balance"]


def test_range_shifts_with_the_starting_balance():
    rows = varied_history()
    forecast = forecast_months(analyze_monthly(rows)["months"])
    base = add_confidence_intervals(
        project_expenses_and_balance(rows), forecast)
    richer_projection = project_expenses_and_balance(rows)
    richer_projection["starting_balance"] += 500
    richer = add_confidence_intervals(richer_projection, forecast)
    for a, b in zip(base["months"], richer["months"]):
        for key in ("balance_low", "balance_typical", "balance_high"):
            assert b[key] == pytest.approx(a[key] + 500)


def test_negative_balance_is_formatted_in_summary():
    rows = [tx(date(2026, m, 5), f"Bill {m}", -1000) for m in range(1, 5)]
    result = with_ranges(rows, months=2)
    assert result["confidence"]["summary"] == (
        "In 8 out of 10 simulations, your balance in June 2026 is "
        "between -$6000.00 and -$6000.00."
    )


def test_no_range_without_enough_history():
    rows = [tx(date(2026, 1, 15), "Paycheck", 1000)]
    projection = project_expenses_and_balance(rows)
    forecast = forecast_months(analyze_monthly(rows)["months"])
    assert forecast is None
    result = add_confidence_intervals(projection, forecast)
    assert result["confidence"] is None
    assert "balance_low" not in result["months"][0]


def test_mismatched_months_are_rejected():
    rows = varied_history()
    projection = project_expenses_and_balance(rows, months=6)
    forecast = forecast_months(analyze_monthly(rows)["months"], months=3)
    with pytest.raises(ValueError):
        add_confidence_intervals(projection, forecast)


# ---- Req 25: predicted cash-shortage warnings (TC-WARN-1, TC-WARN-2) -----
# added by Claude Opus 5.5 on 12/12/26
def with_shortage(rows, starting_balance=None, months=6):
    """Projection plus range and shortage, the same way the route does."""
    projection = project_expenses_and_balance(
        rows, months=months, starting_balance=starting_balance
    )
    forecast = forecast_months(
        analyze_monthly(rows)["months"], months=months,
        starting_balance=projection["starting_balance"],
    )
    add_confidence_intervals(projection, forecast)
    return add_shortage_warning(projection, forecast)


def fake_forecast(projection, risk, lows=None, by_month=None):
    """A forecast dict with a chosen shortage risk."""
    count = len(projection["months"])
    lows = lows or [0.0] * count
    return {
        "simulations": 10_000,
        "shortage_probability": risk,
        "shortage_by_month": by_month or [risk] * count,
        "bands": [{"cumulative_low": low} for low in lows],
    }


@pytest.mark.parametrize("risk, percent, level, message", [
    (1.0, 100, "high", "High risk of running out of money"),
    (0.5, 50, "high", "High risk of running out of money"),
    (0.49, 49, "some", "Some risk of running out of money"),
    (0.2, 20, "some", "Some risk of running out of money"),
    (0.19, 19, None, None),
    (0.0, 0, None, None),
])
def test_warning_follows_the_risk_table(risk, percent, level, message):
    projection = project_expenses_and_balance(history())
    result = add_shortage_warning(projection, fake_forecast(projection, risk))
    shortage = result["shortage"]
    assert shortage["percent"] == percent
    assert shortage["level"] == level
    assert shortage["message"] == message


def test_warning_names_first_month_with_bad_case_below_zero():
    projection = project_expenses_and_balance(
        history(), starting_balance=100)
    # Bad-case running net: the balance is 100 - 50 = 50, then -50, ...
    lows = [-50, -150, -250, -300, -300, -300]
    result = add_shortage_warning(
        projection, fake_forecast(projection, 0.6, lows=lows))
    assert result["shortage"]["first_bad_month"] == "August 2026"
    assert result["shortage"]["bad_case_balance"] == -50
    assert result["shortage"]["watch_month"] is None


def test_first_bad_month_matches_the_table_low_column():
    rows = varied_history()
    result = with_shortage(rows, starting_balance=200)
    shortage = result["shortage"]
    assert shortage["first_bad_month"] is not None
    first_low = next(m for m in result["months"] if m["balance_low"] < 0)
    assert shortage["first_bad_month"] == first_low["label"]
    assert shortage["bad_case_balance"] == first_low["balance_low"]


def test_spread_out_risk_names_the_riskiest_month():
    projection = project_expenses_and_balance(history())
    by_month = [0.02, 0.05, 0.09, 0.08, 0.07, 0.06]
    result = add_shortage_warning(
        projection, fake_forecast(projection, 0.3, by_month=by_month))
    shortage = result["shortage"]
    assert shortage["first_bad_month"] is None
    assert shortage["watch_month"] == "September 2026"
    assert shortage["watch_month_percent"] == 9


def test_raising_starting_balance_lowers_risk_and_updates_warning():
    rows = varied_history()
    risky = with_shortage(rows, starting_balance=0)["shortage"]
    safe = with_shortage(rows, starting_balance=50_000)["shortage"]
    assert risky["level"] == "high"
    assert safe["percent"] < risky["percent"]
    assert safe["percent"] == 0
    assert safe["level"] is None and safe["message"] is None


def test_constant_deficit_is_certain_shortage():
    rows = [tx(date(2026, m, 1), "Rent", -1500) for m in range(1, 5)]
    rows += [tx(date(2026, m, 15), "Paycheck", 1000) for m in range(1, 5)]
    shortage = with_shortage(rows, starting_balance=1000)["shortage"]
    assert shortage["percent"] == 100
    assert shortage["first_bad_month"] == "July 2026"  # 1000-500-500-500


def test_no_risk_or_warning_without_enough_history():
    rows = [tx(date(2026, 1, 15), "Paycheck", 1000)]
    projection = project_expenses_and_balance(rows)
    assert add_shortage_warning(projection, None)["shortage"] is None


def test_no_risk_when_forecast_has_no_starting_balance():
    rows = varied_history()
    projection = project_expenses_and_balance(rows)
    forecast = forecast_months(analyze_monthly(rows)["months"])
    assert add_shortage_warning(projection, forecast)["shortage"] is None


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


def test_route_shows_confidence_range_and_summary(client, make_user, login):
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

    assert "Low (80%)" in html
    assert "High (80%)" in html
    # Start 6 * 1985 = 11910, then +1985 a month for 6 months.
    assert (
        "In 8 out of 10 simulations, your balance in December 2026 is "
        "between $23820.00 and $23820.00."
    ) in html
    assert "What the range means" in html


def test_route_hides_range_with_short_history(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, [("2026-10-01", "Paycheck", 1000)])
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert "Low (80%)" not in html
    assert "out of 10 simulations" not in html
    assert "Upload at least 3 months of transactions" in html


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


# ---- Req 19.3: user-entered starting balance (TC-MC-6) --------------------

def test_starting_balance_defaults_to_dashboard_net_balance():
    result = project_expenses_and_balance(history())
    assert result["starting_balance"] == result["default_starting_balance"]
    assert result["starting_balance_is_custom"] is False


def test_custom_starting_balance_shifts_every_month_equally():
    default = project_expenses_and_balance(history())
    custom = project_expenses_and_balance(
        history(), starting_balance=default["starting_balance"] + 1000
    )
    assert custom["starting_balance_is_custom"] is True
    assert custom["default_starting_balance"] == default["starting_balance"]
    for a, b in zip(default["months"], custom["months"]):
        assert b["end_balance"] == pytest.approx(a["end_balance"] + 1000)


def _six_months(alice):
    add_transactions(alice, [
        (f"2026-{m:02d}-{d:02d}", name, amount)
        for m in range(1, 7)
        for d, name, amount in [
            (15, "Paycheck", 3000),
            (1, "Rent", -1000),
            (10, "Netflix", -15),
        ]
    ])


def test_route_has_starting_balance_box(client, make_user, login):
    alice = make_user("alice")
    _six_months(alice)
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)
    assert 'name="starting_balance"' in html
    # Default is the dashboard net balance: 6 * (3000 - 1000 - 15).
    assert 'value="11910.00"' in html


def test_route_uses_entered_starting_balance(client, make_user, login):
    alice = make_user("alice")
    _six_months(alice)
    login(alice)

    html = client.get(
        "/analysis/projection?starting_balance=$1,000"
    ).get_data(as_text=True)
    assert 'value="1000.00"' in html
    assert "Reset to dashboard balance" in html


def test_route_ignores_bad_starting_balance(client, make_user, login):
    alice = make_user("alice")
    _six_months(alice)
    login(alice)

    html = client.get(
        "/analysis/projection?starting_balance=abc"
    ).get_data(as_text=True)
    assert "Starting balance must be a number" in html
    assert 'value="11910.00"' in html


def deficit_rows():
    """Jan-Jun 2026: earn $1000, pay $1500 rent, every month."""
    return [
        (f"2026-{m:02d}-{d:02d}", name, amount)
        for m in range(1, 7)
        for d, name, amount in [(15, "Paycheck", 1000), (1, "Rent", -1500)]
    ]


def test_route_shows_red_shortage_warning(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, deficit_rows())
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert "Shortage Risk" in html
    assert ">100%</h2>" in html
    assert "shortage-high" in html
    assert "High risk of running out of money" in html
    # Starts at 6 * -500 = -3000, so July is already below $0.
    assert "it first goes below $0 in" in html
    assert "<strong>July 2026</strong>" in html


def test_route_warning_updates_with_starting_balance(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, deficit_rows())
    login(alice)

    html = client.get(
        "/analysis/projection?starting_balance=100000"
    ).get_data(as_text=True)

    assert "Shortage Risk" in html
    assert ">0%</h2>" in html
    assert "running out of money" not in html


def test_route_no_shortage_risk_with_short_history(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, [
        ("2026-10-01", "Paycheck", 1000),
        ("2026-10-02", "Rent", -5000),
    ])
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert "Shortage Risk" not in html
    assert "running out of money" not in html
    assert "goes below zero" not in html
