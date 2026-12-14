"""
Description:
Emergency fund recommendation calculator (Req 26).

The target is average monthly expenses (Req 15) times a number of months.
The less steady the income (Req 24), the more months are recommended:

    Stable    3 months
    Moderate  6 months
    Volatile  9 months

The user enters their current savings and how much they can save per
month, and can change the number of months:

    months to goal = (target - current savings) / monthly saving, rounded up

Savings at or above the target means the goal is already reached. The
Emergency Fund page uses plan_emergency_fund(); the PDF report (Req 32)
uses emergency_fund_target().

Dependencies:
- services.monthly_analysis (analyze_monthly) for average expenses (Req 15)
- services.income_stability (income_stability) for the label (Req 24)
- services.monte_carlo (MIN_HISTORY_MONTHS)
"""
import math

from services.income_stability import income_stability
from services.monte_carlo import MIN_HISTORY_MONTHS
from services.monthly_analysis import analyze_monthly
# Let claude cook here (Aidan, 12/13/26)

RECOMMENDED_MONTHS = {
    "Stable": 3,
    "Moderate": 6,
    "Volatile": 9,
}

# Range the user can pick for "months of expenses".
MIN_MONTHS = 1
MAX_MONTHS = 24


def recommended_months(stability_label):
    """Months of expenses to keep saved for a stability label."""
    try:
        return RECOMMENDED_MONTHS[stability_label]
    except KeyError:
        raise ValueError(f"Unknown stability label: {stability_label!r}")


def emergency_fund_target(average_monthly_expenses, stability_label,
                          months=None):
    """Recommended emergency fund.

    `months` overrides the recommendation (Req 26 lets the user change
    it). Returns a dict with months, average_monthly_expenses and target.
    e.g. $2,000 a month with a Moderate score -> 6 months -> $12,000.
    """
    if months is None:
        months = recommended_months(stability_label)
    if months < 1:
        raise ValueError("months must be at least 1.")
    average = round(float(average_monthly_expenses), 2)
    return {
        "months": months,
        "stability_label": stability_label,
        "average_monthly_expenses": average,
        "target": round(average * months, 2),
    }


def _cents(value):
    return int(round(float(value) * 100))

# following 100ish lines were claude opus 5.5, 12/23/26, Aidan verified
def months_to_goal(target, current_savings, monthly_saving):
    """Months of saving needed to reach `target`, rounded up.

    Returns 0 when savings already cover the target ("Goal reached").
    Works in whole cents so $9,000 / $500 is exactly 18, never 18.0000001.
    e.g. target $12,000, $3,000 saved, $500 a month -> 18.
    """
    remaining = _cents(target) - _cents(current_savings)
    if remaining <= 0:
        return 0
    per_month = _cents(monthly_saving)
    if per_month <= 0:
        raise ValueError("monthly_saving must be more than $0.")
    return -(-remaining // per_month)  # ceiling division


def parse_money(raw, label):
    """Read a dollar amount typed by the user.

    Returns (value, error). Empty, non-numeric and negative amounts are
    rejected with a message for the page. "$1,250.50" works.
    """
    text = (raw or "").strip().replace("$", "").replace(",", "")
    if not text:
        return None, f"Enter your {label}."
    try:
        value = float(text)
    except ValueError:
        return None, f"{label.capitalize()} must be a number, like 1250.00."
    if not math.isfinite(value):
        return None, f"{label.capitalize()} must be a number, like 1250.00."
    if value < 0:
        return None, f"{label.capitalize()} can't be negative."
    return round(value, 2), None


def parse_months(raw, default):
    """Read the "months of expenses" box. Blank means `default`."""
    text = (raw or "").strip()
    if not text:
        return default, None
    try:
        months = int(text)
    except ValueError:
        return default, (
            f"Months must be a whole number from {MIN_MONTHS} to {MAX_MONTHS}."
        )
    if not MIN_MONTHS <= months <= MAX_MONTHS:
        return default, (
            f"Months must be a whole number from {MIN_MONTHS} to {MAX_MONTHS}."
        )
    return months, None


def plan_emergency_fund(transactions, form=None):
    """Everything the Emergency Fund page shows.

    `transactions` is the logged-in user's rows. `form` holds what the
    user typed (request.args): "months", "savings", "monthly_saving".
    Before the form is submitted (no "savings" key) nothing is rejected;
    the page shows the target and asks for the two amounts.

    Returns a dict:
      has_data, enough_history, history_months
      stability          from income_stability (label and score)
      average_monthly_expenses
      recommended_months 3, 6 or 9 from the stability label
      months             months used (the user's choice or recommended)
      months_is_custom   True when the user changed it
      target             average expenses times months
      submitted          True once the user pressed Calculate
      savings, monthly_saving   the amounts read, or None
      errors             {"months"|"savings"|"monthly_saving": message}
      goal_reached       True when savings are at or above the target
      months_to_goal     whole months, or None if it can't be worked out
      remaining          target minus savings (0 when reached)
    """
    form = form or {}
    analysis = analyze_monthly(list(transactions))
    history = analysis["months"]
    plan = {
        "has_data": bool(history),
        "enough_history": len(history) >= MIN_HISTORY_MONTHS,
        "history_months": len(history),
        "stability": None,
        "average_monthly_expenses": round(float(analysis["average_expenses"]), 2),
        "recommended_months": None,
        "months": None,
        "months_is_custom": False,
        "target": None,
        "submitted": "savings" in form,
        "savings": None,
        "monthly_saving": None,
        "errors": {},
        "goal_reached": False,
        "months_to_goal": None,
        "remaining": None,
    }
    if not plan["enough_history"]:
        return plan

    stability = income_stability(history)
    recommended = recommended_months(stability["label"])
    months, months_error = parse_months(form.get("months"), recommended)
    fund = emergency_fund_target(
        plan["average_monthly_expenses"], stability["label"], months=months
    )
    plan.update({
        "stability": stability,
        "recommended_months": recommended,
        "months": months,
        "months_is_custom": months != recommended,
        "target": fund["target"],
    })
    if months_error:
        plan["errors"]["months"] = months_error

    if not plan["submitted"]:
        return plan

    savings, error = parse_money(form.get("savings"), "current savings")
    if error:
        plan["errors"]["savings"] = error
        return plan
    plan["savings"] = savings
    plan["remaining"] = round(max(plan["target"] - savings, 0), 2)

    if savings >= plan["target"]:
        plan["goal_reached"] = True
        plan["months_to_goal"] = 0
        # The monthly amount doesn't matter once the goal is reached, but
        # a bad value is still read back so the box keeps what was typed.
        plan["monthly_saving"], _ = parse_money(
            form.get("monthly_saving"), "monthly saving")
        return plan

    monthly, error = parse_money(form.get("monthly_saving"), "monthly saving")
    if not error and monthly == 0:
        error = "Monthly saving must be more than $0 to reach the goal."
    if error:
        plan["errors"]["monthly_saving"] = error
        return plan
    plan["monthly_saving"] = monthly
    plan["months_to_goal"] = months_to_goal(plan["target"], savings, monthly)
    return plan
