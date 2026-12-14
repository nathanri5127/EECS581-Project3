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
from datetime import date
from io import BytesIO

from flask import Blueprint, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from models.transaction import Transaction
from services.recurring_analysis import find_recurring_expenses
from services.seasonal_analysis import analyze_seasonal_patterns
from services.monte_carlo import MIN_HISTORY_MONTHS
from services.scenarios import plan_scenarios
from services.budgeting import recommend_budget
from services.emergency_fund import MAX_MONTHS, MIN_MONTHS, plan_emergency_fund
from services.projection import build_forecast_page
from services.report import build_report, render_report_pdf, report_filename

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
    # Req 21 and Req 25: the 80% range and the shortage risk come from the
    # Monte Carlo simulation over the same months and starting balance as
    # the table; both are None with fewer than MIN_HISTORY_MONTHS months.
    # build_forecast_page is shared with the PDF report (Req 32), so the
    # PDF always shows the same numbers as this page.
    projection = build_forecast_page(
        transactions, starting_balance=starting_balance
    )

    return render_template(
        "projection.html",
        projection=projection,
        min_history_months=MIN_HISTORY_MONTHS,
        balance_error=balance_error,
    )


@patterns_bp.route("/analysis/projection/report.pdf")
@login_required
def projection_report():
    """Req 32: download the forecast report as a PDF.

    Only the logged-in user's transactions are read, and @login_required
    sends a logged-out visitor to the login page. The starting balance
    from the Projections page box is passed along, so the PDF matches the
    page the user was looking at. Without enough history there is no
    report: the button is disabled, and a direct visit goes back to the
    Projections page, which shows the reason.
    """
    # Let claude cook here (Aidan, 12/13/26)
    transactions = Transaction.query.filter_by(user_id=current_user.id).all()
    starting_balance, _ = _read_starting_balance(
        request.args.get("starting_balance", "")
    )
    report = build_report(
        transactions,
        starting_balance=starting_balance,
        today=date.today(),
        username=current_user.username,
    )
    if not report["available"]:
        return redirect(url_for("patterns.projection"))

    return send_file(
        BytesIO(render_report_pdf(report)),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=report_filename(report["date"]),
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


@patterns_bp.route("/analysis/emergency-fund")
@login_required
def emergency_fund():
    """Req 26: emergency fund recommendation calculator.

    The form submits with GET, so the numbers stay in the address and the
    page can be reloaded or shared with itself. Only the logged-in user's
    transactions are read.
    """
    transactions = Transaction.query.filter_by(user_id=current_user.id).all()
    return render_template(
        "emergency_fund.html",
        plan=plan_emergency_fund(transactions, request.args),
        min_history_months=MIN_HISTORY_MONTHS,
        min_months=MIN_MONTHS,
        max_months=MAX_MONTHS,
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