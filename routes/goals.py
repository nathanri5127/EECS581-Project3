"""
Description:
Routes for the Goals page (Req 30 - Financial Goals Creation,
Req 30.1 - Goal Progress Tracking).

Responsibilities:
- List the logged-in user's goals with their progress
- Add, edit and delete goals
- Make sure a user can only ever see or change their own goals

Dependencies:
- Flask
- Flask-Login
- services.goals (validation and progress)
- services.monthly_analysis, services.monte_carlo (typical monthly net
  used for On track / At risk)

Author: Maxwell Phachanla, with Claude Opus 5.5
"""
from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from extensions import db
from models.goal import Goal
from models.transaction import Transaction
from services.goals import goal_progress, parse_goal_form, typical_monthly_net
from services.monte_carlo import MIN_HISTORY_MONTHS, forecast_months
from services.monthly_analysis import analyze_monthly

goals_bp = Blueprint(
    "goals",
    __name__
)


def _own_goal(goal_id):
    # Only find the goal if it belongs to the logged-in user, so another
    # user's goal id gives a 404 instead of their data.
    return (
        Goal.query
        .filter_by(id=goal_id, user_id=current_user.id)
        .first_or_404()
    )


def _render_goals(form=None, editing=None, status=200):
    """Build the Goals page: every goal with its progress, plus the forms."""
    today = date.today()

    # Transactions are encrypted, so the forecast is built in Python from
    # the decrypted rows, the same way as the Monthly Analysis page.
    transactions = (
        Transaction.query
        .filter_by(user_id=current_user.id)
        .all()
    )
    analysis = analyze_monthly(transactions)
    monthly_net = typical_monthly_net(forecast_months(analysis["months"]))

    goals = (
        Goal.query
        .filter_by(user_id=current_user.id)
        .order_by(Goal.target_date, Goal.id)
        .all()
    )
    rows = [
        {
            "goal": goal,
            "progress": goal_progress(
                goal.target_amount,
                goal.saved_amount,
                goal.target_date,
                today,
                monthly_net,
            ),
        }
        for goal in goals
    ]

    return render_template(
        "goals.html",
        rows=rows,
        form=form or {},
        editing=editing,
        monthly_net=monthly_net,
        min_history_months=MIN_HISTORY_MONTHS,
        today=today,
    ), status


@goals_bp.route("/goals")
@login_required
def goals():
    return _render_goals()


@goals_bp.route("/goals", methods=["POST"])
@login_required
def create_goal():
    values, errors = parse_goal_form(request.form, date.today())
    if errors:
        for error in errors:
            flash(error, "error")
        # Re-show the form with what the user typed.
        return _render_goals(form=request.form, status=400)

    db.session.add(Goal(user_id=current_user.id, **values))
    db.session.commit()
    flash(f'Goal "{values["name"]}" added.', "success")
    return redirect(url_for("goals.goals"))


@goals_bp.route("/goals/<int:goal_id>/edit")
@login_required
def edit_goal(goal_id):
    goal = _own_goal(goal_id)
    form = {
        "name": goal.name,
        "target_amount": f"{goal.target_amount:.2f}",
        "saved_amount": f"{goal.saved_amount:.2f}",
        "target_date": goal.target_date.isoformat(),
    }
    return _render_goals(form=form, editing=goal)


@goals_bp.route("/goals/<int:goal_id>/edit", methods=["POST"])
@login_required
def update_goal(goal_id):
    goal = _own_goal(goal_id)
    values, errors = parse_goal_form(
        request.form,
        date.today(),
        current_date=goal.target_date,
    )
    if errors:
        for error in errors:
            flash(error, "error")
        return _render_goals(form=request.form, editing=goal, status=400)

    for field, value in values.items():
        setattr(goal, field, value)
    db.session.commit()
    flash(f'Goal "{goal.name}" updated.', "success")
    return redirect(url_for("goals.goals"))


@goals_bp.route("/goals/<int:goal_id>/delete", methods=["POST"])
@login_required
def delete_goal(goal_id):
    goal = _own_goal(goal_id)
    name = goal.name
    db.session.delete(goal)
    db.session.commit()
    flash(f'Goal "{name}" deleted.', "success")
    return redirect(url_for("goals.goals"))
