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
from flask import Blueprint, render_template
from flask_login import current_user, login_required

from models.transaction import Transaction
from services.recurring_analysis import find_recurring_expenses
from services.seasonal_analysis import analyze_seasonal_patterns
from services.monte_carlo import MIN_HISTORY_MONTHS, forecast_months
from services.monthly_analysis import analyze_monthly
from services.projection import (
    add_confidence_intervals,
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
    # projection code added 12/6/26 by Claude Opus 5.5. Verified that the projection is working correctly and returns the expected results.
    projection = project_expenses_and_balance(transactions)

    # Req 21: 80% range for each month, from the Monte Carlo simulation
    # over the same months. forecast_months returns None (no range shown)
    # when there are fewer than MIN_HISTORY_MONTHS months of history.
    forecast = None
    if projection["has_data"]:
        forecast = forecast_months(
            analyze_monthly(transactions)["months"],
            months=len(projection["months"]),
        )
    add_confidence_intervals(projection, forecast)

    return render_template(
        "projection.html",
        projection=projection,
        min_history_months=MIN_HISTORY_MONTHS,
    )