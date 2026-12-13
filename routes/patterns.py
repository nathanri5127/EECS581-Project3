"""
Description: 
This file contains the routes for analyzing recurring and seasonal patterns
in user transactions, and for projecting future expenses and balance.

Responsibilities:
- Analyze recurring expenses
- Analyze seasonal patterns
- Project future expenses and balance

Dependencies:
- Flask
"""
import math

from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from models.transaction import Transaction
from services.recurring_analysis import find_recurring_expenses
from services.seasonal_analysis import analyze_seasonal_patterns
from services.monte_carlo import MIN_HISTORY_MONTHS, forecast_months
from services.monthly_analysis import analyze_monthly
from services.scenarios import plan_scenarios
from services.budgeting import recommend_budget
from services.projection import (
    add_confidence_intervals,
    add_shortage_warning,
    project_expenses_and_balance,
)

patterns_bp = Blueprint(
    "patterns",
    __name__
)


@patterns_bp.route("/analysis/recurring-seasonal") # make a new path; Author : Fabrizio Falcon
@login_required
def patterns():
    transactions = (
        Transaction.query
        .filter_by(
            user_id=current_user.id
        )
        .all()
    )
    return render_template(
        "patterns.html",
        recurring=find_recurring_expenses(transactions),
        seasonal=analyze_seasonal_patterns(transactions)
    )



@patterns_bp.route("/analysis/projection")
@login_required
def projection():
    transactions = (
        Transaction.query
        .filter_by(
            user_id=current_user.id
        )
        .all()
    )
    # Req 19.3: the user can type a starting balance. Blank means use the
    # dashboard net balance; anything that isn't a number is ignored and
    # the page says so.
    starting_balance, balance_error = _read_starting_balance(
        request.args.get("starting_balance", "")
    )

    # projection code added 12/6/26 by Claude Opus 5.5. Verified that the projection is working correctly and returns the expected results.
    projection = project_expenses_and_balance(
        transactions, starting_balance=starting_balance
    )

    # Req 21 and Req 25: the 80% range and the shortage risk both come
    # from the Monte Carlo simulation over the same months, starting from
    # the same balance as the table. forecast_months returns None (no
    # range, risk or warning shown) when there are fewer than
    # MIN_HISTORY_MONTHS months of history.
    forecast = None
    if projection["has_data"]:
        forecast = forecast_months(
            analyze_monthly(transactions)["months"],
            months=len(projection["months"]),
            starting_balance=projection["starting_balance"],
        )
    add_confidence_intervals(projection, forecast)
    add_shortage_warning(projection, forecast)

    return render_template(
        "projection.html",
        projection=projection,
        min_history_months=MIN_HISTORY_MONTHS,
        balance_error=balance_error,
    )


@patterns_bp.route("/analysis/scenarios")
@login_required
def scenarios():
    """Sprint 4: best, average and worst case balance projections."""
    transactions = Transaction.query.filter_by(user_id=current_user.id).all()
    starting_balance, balance_error = _read_starting_balance(
        request.args.get("starting_balance", "")
    )
    plan = plan_scenarios(transactions, starting_balance=starting_balance)
    return render_template(
        "scenarios.html", plan=plan, balance_error=balance_error
    )


@patterns_bp.route("/analysis/budget")
@login_required
def budget():
    """Req 27: forecast-based budgeting recommendations.

    Read fresh on every visit, so a category change on the dashboard
    (Req 12.1) shows up here right away. Programmer: Dillon Figueredo
    """
    transactions = Transaction.query.filter_by(user_id=current_user.id).all()
    return render_template(
        "budget.html",
        budget=recommend_budget(transactions),
        min_history_months=MIN_HISTORY_MONTHS,
    )


def _read_starting_balance(raw):
    """Turn the Starting Balance box into a number.

    Returns (value, error): value is None when the box is blank or bad,
    error is a message for the page when the text wasn't a number.
    "$1,250.50" and "1250.5" both work.
    """
    text = raw.strip().replace("$", "").replace(",", "")
    if not text:
        return None, None
    try:
        value = float(text)
    except ValueError:
        return None, "Starting balance must be a number, like 1250.00."
    if not math.isfinite(value):
        return None, "Starting balance must be a number, like 1250.00."
    return value, None