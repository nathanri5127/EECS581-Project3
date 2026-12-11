"""
Description:
Validation and progress tracking for savings goals
(Req 30 - Financial Goals Creation, Req 30.1 - Goal Progress Tracking).

Responsibilities:
- Check a goal form: name, target amount, amount saved, target date
- Work out each goal's progress, the saving still needed per month, and
  its status (Complete, Overdue, On track, At risk)

Dependencies:
- None (plain Python; the route passes in today's date and the forecast)

How progress works:
  percent          = saved / target, capped at 100%
  needed per month = (target - saved) / months left
  Complete  - saved is at or above the target
  Overdue   - the target date has passed and the goal is not complete
  On track  - the forecast's typical monthly net covers the amount needed
  At risk   - it does not
  No forecast - fewer than 3 months of history, so there is nothing to
                compare against

Author: Maxwell Phachanla, with Claude Opus 5.5
"""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_NAME_LENGTH = 100
CENT = Decimal("0.01")

COMPLETE = "Complete"
OVERDUE = "Overdue"
ON_TRACK = "On track"
AT_RISK = "At risk"
NO_FORECAST = "No forecast"


def _parse_money(text):
    """Return a Decimal for a dollar amount like "1,500.00", or None."""
    cleaned = (text or "").strip().replace(",", "").replace("$", "")
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_goal_form(form, today, current_date=None):
    """
    Validate the add/edit goal form.

    `form` is a dict-like object with name, target_amount, saved_amount and
    target_date (YYYY-MM-DD). `current_date` is the goal's existing target
    date when editing: keeping it is allowed even if it has passed, so an
    overdue goal can still have its saved amount updated.

    Returns (values, errors). `values` holds the cleaned fields when there
    are no errors.
    """
    errors = []

    name = (form.get("name") or "").strip()
    if not name:
        errors.append("Goal name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Goal name must be {MAX_NAME_LENGTH} characters or fewer.")

    target_amount = _parse_money(form.get("target_amount"))
    if target_amount is None:
        errors.append("Target amount must be a number.")
    elif target_amount <= 0:
        errors.append("Target amount must be greater than $0.")

    # Blank means nothing saved yet.
    saved_text = (form.get("saved_amount") or "").strip()
    saved_amount = _parse_money(saved_text) if saved_text else Decimal("0.00")
    if saved_amount is None:
        errors.append("Amount saved must be a number.")
    elif saved_amount < 0:
        errors.append("Amount saved cannot be negative.")

    target_date = None
    date_text = (form.get("target_date") or "").strip()
    if not date_text:
        errors.append("Target date is required.")
    else:
        try:
            target_date = date.fromisoformat(date_text)
        except ValueError:
            errors.append("Target date must be a valid date.")
        else:
            if target_date <= today and target_date != current_date:
                errors.append("Target date must be in the future.")

    if errors:
        return None, errors

    return {
        "name": name,
        "target_amount": target_amount,
        "saved_amount": saved_amount,
        "target_date": target_date,
    }, []


def months_left(today, target_date):
    """
    Whole months from today until the target date, at least 1.

    Dec 11 to Jun 11 is 6 months; Dec 11 to Jun 1 is 5 (June 11 isn't
    reached). Anything under a month still counts as 1 so the saving
    needed per month is never divided by zero.
    """
    months = (target_date.year - today.year) * 12 + (target_date.month - today.month)
    if target_date.day < today.day:
        months -= 1
    return max(1, months)


def typical_monthly_net(forecast):
    """Typical (median) net per month from the Monte Carlo forecast, or None."""
    if not forecast:
        return None
    return Decimal(str(forecast["typical_total"])) / forecast["months"]


def goal_progress(target_amount, saved_amount, target_date, today, monthly_net):
    """
    Progress for one goal.

    `monthly_net` is the forecast's typical monthly net (see
    typical_monthly_net), or None when there isn't enough history.

    Returns a dict:
        percent:           0-100, saved as a share of the target
        remaining:         amount still to save (0 when complete)
        months_left:       whole months until the target date
        needed_per_month:  remaining / months_left, or None when the goal
                           is complete or overdue
        status:            Complete, Overdue, On track, At risk, or
                           No forecast
    """
    target = Decimal(target_amount)
    saved = Decimal(saved_amount)

    percent = min(100, int((saved / target * 100).to_integral_value(ROUND_HALF_UP)))
    remaining = max(Decimal("0"), target - saved)
    months = months_left(today, target_date)

    if saved >= target:
        status, needed = COMPLETE, None
    elif target_date < today:
        status, needed = OVERDUE, None
    else:
        needed = (remaining / months).quantize(CENT, rounding=ROUND_HALF_UP)
        if monthly_net is None:
            status = NO_FORECAST
        elif monthly_net >= needed:
            status = ON_TRACK
        else:
            status = AT_RISK

    return {
        "percent": percent,
        "remaining": remaining,
        "months_left": months,
        "needed_per_month": needed,
        "status": status,
    }
