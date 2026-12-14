"""
Description:
Projects future expenses and the account balance, month by month.

Responsibilities:
- Schedule the next charges of each recurring expense (from the
  recurring expense detector) on their real dates
- Estimate everything else the user spends as a monthly average
- Add an income assumption and roll the balance forward

Dependencies:
- pandas
- services.recurring_analysis (find_recurring_expenses, FREQUENCIES)
- services.analysis_utils (transactions_to_frame)
- services.monte_carlo (MIN_HISTORY_MONTHS, CONFIDENCE_LEVEL)

How it works:
  1. Start from the user's current net balance (all income minus all
     expenses, same as the dashboard).
  2. Recurring expenses (rent, Netflix, ...) are projected on their
     schedule: a monthly bill lands once a month, a yearly one only if
     its date falls inside the projection window.
  3. All other spending (food, shopping, ...) is projected as the average
     monthly amount of the non-recurring expenses in the history.
  4. Income is projected as the average monthly income (or a number the
     caller passes in, e.g. from a future income projection).
  5. Balance each month = previous balance + income - expenses.

The projection starts the month AFTER the user's latest transaction, so
it works the same on old uploads as on fresh ones.

add_shortage_warning() (Req 25) works out the chance the balance goes
below $0 in the same simulation and picks the warning to show.

add_confidence_intervals() (Req 21) then adds an 80% range to each month:
the 10th to 90th percentile balance across the Monte Carlo simulated
futures from services.monte_carlo.forecast_months.
"""
import calendar
from datetime import date

import pandas as pd

from services.analysis_utils import transactions_to_frame
from services.monte_carlo import (
    CONFIDENCE_LEVEL,
    MIN_HISTORY_MONTHS,
    forecast_months,
)
from services.monthly_analysis import analyze_monthly
from services.recurring_analysis import (
    FREQUENCIES,
    find_recurring_expenses,
    normalize_description,
)

DEFAULT_MONTHS = 6

# A recurring expense whose last charge is older than this many periods
# is treated as cancelled and is not projected.
STALE_AFTER_PERIODS = 2

_FREQ_BY_LABEL = {f["label"]: f for f in FREQUENCIES}


def _nth_charge(last_date, label, k):
    """Date of the k-th charge after `last_date` (k = 1, 2, ...).

    Counting from the original date (instead of adding one period to the
    previous result) keeps a "31st of the month" bill from drifting to the
    28th after February.
    """
    last = pd.Timestamp(last_date)
    if label == "Weekly":
        return last + pd.DateOffset(days=7 * k)
    if label == "Biweekly":
        return last + pd.DateOffset(days=14 * k)
    if label == "Monthly":
        return last + pd.DateOffset(months=k)
    if label == "Quarterly":
        return last + pd.DateOffset(months=3 * k)
    return last + pd.DateOffset(years=k)


def _add_months(year, month, offset):
    index = year * 12 + (month - 1) + offset
    return index // 12, index % 12 + 1


def _empty(skipped, start_balance):
    return {
        "has_data": False,
        "skipped": skipped,
        "history_months": 0,
        "short_history": False,
        "starting_balance": start_balance,
        "ending_balance": start_balance,
        "months": [],
        "recurring_items": [],
        "ended_items": [],
        "baseline_monthly_expenses": 0.0,
        "monthly_income": 0.0,
        "income_is_assumed": True,
        "income_history": [],
        "other_spending_history": [],
        "lowest_balance": start_balance,
        "lowest_balance_label": None,
        "first_negative_label": None,
        "average_monthly_expenses": 0.0,
        "total_expenses": 0.0,
    }


def project_expenses_and_balance(
    transactions, months=DEFAULT_MONTHS, monthly_income=None,
    starting_balance=None, baseline_monthly_expenses=None,
):
    """Project expenses and balance for the next `months` months.

    `transactions` is any list of objects with .date, .description,
    .amount and .category (Transaction rows or simple test objects).
    `monthly_income` overrides the income assumption (a positive number);
    when None, the average monthly income of the history is used.
    `starting_balance` (Req 19.3) overrides the balance the projection
    starts from; when None, the net balance of all transactions (the
    dashboard net balance) is used.
    `baseline_monthly_expenses` (Sprint 4 scenario planner) overrides the
    average non-recurring spending per month; recurring charges are not
    affected. When None, the history average is used.

    Returns a dict (it also includes `income_history` and
    `other_spending_history`: the real per-month series, oldest first):
      has_data                  False if no transaction had a readable date
      skipped                   rows ignored because the date was unreadable
      history_months            months between first and last transaction
      short_history             True when below MIN_HISTORY_MONTHS
      starting_balance          balance the projection starts from
      default_starting_balance  net balance of all transactions
      starting_balance_is_custom True when the caller passed one
      ending_balance            balance at the end of the projection
      months                    one dict per future month:
                                  label, year, month, income,
                                  recurring_expenses, other_expenses,
                                  total_expenses, net, start_balance,
                                  end_balance, charges
                                (charges: list of dicts with description,
                                date, amount for scheduled recurring
                                charges)
      recurring_items           recurring expenses that were projected
      ended_items               recurring expenses that look cancelled
      baseline_monthly_expenses average non-recurring spending per month
      monthly_income            income used per month
      income_is_assumed         True unless the caller passed monthly_income
      lowest_balance / lowest_balance_label
      first_negative_label      first month ending below zero, or None
      average_monthly_expenses / total_expenses  over the projection
    """
    if months < 1:
        raise ValueError("months must be positive.")

    all_transactions = list(transactions)
    start_balance = round(
        sum(float(t.amount) for t in all_transactions), 2
    )
    default_balance = start_balance
    if starting_balance is not None:
        start_balance = round(float(starting_balance), 2)

    df, skipped = transactions_to_frame(all_transactions)
    if df.empty:
        result = _empty(skipped, start_balance)
        result["default_starting_balance"] = default_balance
        result["starting_balance_is_custom"] = starting_balance is not None
        return result

    df = df.copy()
    df["period"] = df["date"].dt.to_period("M")
    first_period, last_period = df["period"].min(), df["period"].max()
    full_range = pd.period_range(first_period, last_period, freq="M")
    history_months = len(full_range)
    anchor = df["date"].max()

    # --- recurring expenses: split into active and ended ---------------
    detected = find_recurring_expenses(all_transactions)["items"]
    active, ended = [], []
    for item in detected:
        freq = _FREQ_BY_LABEL[item["frequency"]]
        age_days = (anchor.date() - item["last_date"]).days
        if age_days > STALE_AFTER_PERIODS * freq["days"] + freq["tolerance"]:
            ended.append(item)
        else:
            active.append(item)

    # Spending that belongs to a detected recurring merchant (active or
    # ended) is not part of the "everyday" baseline.
    recurring_keys = {
        normalize_description(item["description"]) for item in detected
    }

    # --- baseline: average monthly spending outside recurring ----------
    expenses = df[df["amount"] < 0].copy()
    expenses["key"] = expenses["description"].map(normalize_description)
    other = expenses[~expenses["key"].isin(recurring_keys)]
    other_monthly = (
        (-other.groupby("period")["amount"].sum())
        .reindex(full_range, fill_value=0.0)
    )
    baseline = float(other_monthly.mean())
    other_spending_history = [round(float(v), 2) for v in other_monthly]
    if baseline_monthly_expenses is not None:
        baseline = float(baseline_monthly_expenses)

    # --- income assumption ---------------------------------------------
    income_is_assumed = monthly_income is None
    income_by_month = (
        df[df["amount"] > 0].groupby("period")["amount"].sum()
        .reindex(full_range, fill_value=0.0)
    )
    income_history = [round(float(v), 2) for v in income_by_month]
    if income_is_assumed:
        monthly_income = float(income_by_month.mean())
    monthly_income = float(monthly_income)

    # --- project month by month ----------------------------------------
    first_year, first_month = _add_months(
        last_period.year, last_period.month, 1
    )
    window_start = pd.Timestamp(first_year, first_month, 1)

    projected = []
    for offset in range(months):
        year, month = _add_months(first_year, first_month, offset)
        projected.append({
            "label": f"{calendar.month_name[month]} {year}",
            "year": year,
            "month": month,
            "charges": [],
        })

    for item in active:
        last_date = pd.Timestamp(item["last_date"])
        k = 1
        while True:
            when = _nth_charge(last_date, item["frequency"], k)
            k += 1
            if when < window_start:
                continue
            slot = (when.year - first_year) * 12 + (when.month - first_month)
            if slot >= months:
                break
            projected[slot]["charges"].append({
                "description": item["description"],
                "date": when.date(),
                "amount": item["average_amount"],
            })

    balance = start_balance
    lowest = None
    first_negative = None
    for row in projected:
        row["charges"].sort(key=lambda c: (c["date"], c["description"]))
        recurring_total = sum(c["amount"] for c in row["charges"])
        total = recurring_total + baseline
        net = monthly_income - total
        row["income"] = round(monthly_income, 2)
        row["recurring_expenses"] = round(recurring_total, 2)
        row["other_expenses"] = round(baseline, 2)
        row["total_expenses"] = round(total, 2)
        row["net"] = round(net, 2)
        row["start_balance"] = round(balance, 2)
        balance += net
        row["end_balance"] = round(balance, 2)
        if lowest is None or row["end_balance"] < lowest["end_balance"]:
            lowest = row
        if first_negative is None and row["end_balance"] < 0:
            first_negative = row

    total_expenses = sum(r["total_expenses"] for r in projected)
    return {
        "has_data": True,
        "skipped": skipped,
        "history_months": history_months,
        "short_history": history_months < MIN_HISTORY_MONTHS,
        "starting_balance": start_balance,
        "default_starting_balance": default_balance,
        "starting_balance_is_custom": starting_balance is not None,
        "ending_balance": round(balance, 2),
        "months": projected,
        "recurring_items": active,
        "ended_items": ended,
        "baseline_monthly_expenses": round(baseline, 2),
        "monthly_income": round(monthly_income, 2),
        "income_is_assumed": income_is_assumed,
        "income_history": income_history,
        "other_spending_history": other_spending_history,
        "lowest_balance": lowest["end_balance"],
        "lowest_balance_label": lowest["label"],
        "first_negative_label": (
            first_negative["label"] if first_negative else None
        ),
        "average_monthly_expenses": round(total_expenses / months, 2),
        "total_expenses": round(total_expenses, 2),
    }


# ---- Req 21: forecast confidence intervals --------------------------------
# Added by Claude Opus 5.5 on 12/6/26. 
# Verified that the projection is working correctly and returns the expected results.
def _money(value):
    """-1234.5 -> "-$1234.50", the same format as the forecast table."""
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):.2f}"


def add_confidence_intervals(projection, forecast):
    """Add the 80% balance range (Req 21) to each projected month.

    `projection` is the dict from project_expenses_and_balance() and
    `forecast` is the dict from services.monte_carlo.forecast_months()
    for the same number of months, or None when there isn't enough
    history to simulate.

    forecast_months() reports percentiles of the running total of net
    cash. A month's balance is the starting balance plus that running
    total, and adding the same amount to every simulated future does not
    change which futures are in the bottom or top 10%, so:

        balance percentile = starting balance + running-net percentile

    Each row in projection["months"] gets:
      balance_low      10th percentile balance (bad case)
      balance_typical  median balance
      balance_high     90th percentile balance (good case)
    Percentiles are ordered, so low <= typical <= high always holds.

    projection["confidence"] is set to None when there is no forecast,
    otherwise to a dict for the page:
      level        width of the range in percent (80)
      in_ten       the same as "N out of 10" (8)
      simulations  number of simulated futures
      label        the last forecast month, e.g. "May 2027"
      low, typical, high   that month's balances
      summary      the sentence shown under the forecast table

    Returns `projection` (changed in place).
    """
    projection["confidence"] = None
    rows = projection["months"]
    if not forecast or not rows:
        return projection

    bands = forecast["bands"]
    if len(bands) != len(rows):
        raise ValueError(
            "forecast and projection must cover the same number of months."
        )

    start = projection["starting_balance"]
    for row, band in zip(rows, bands):
        row["balance_low"] = round(start + band["cumulative_low"], 2)
        row["balance_typical"] = round(start + band["cumulative_typical"], 2)
        row["balance_high"] = round(start + band["cumulative_high"], 2)

    last = rows[-1]
    level = forecast.get("confidence_level", CONFIDENCE_LEVEL)
    in_ten = level // 10
    projection["confidence"] = {
        "level": level,
        "in_ten": in_ten,
        "simulations": forecast["simulations"],
        "label": last["label"],
        "low": last["balance_low"],
        "typical": last["balance_typical"],
        "high": last["balance_high"],
        "summary": (
            f"In {in_ten} out of 10 simulations, your balance in "
            f"{last['label']} is between {_money(last['balance_low'])} "
            f"and {_money(last['balance_high'])}."
        ),
    }
    return projection


# ---- Req 25: predicted cash-shortage warnings -----------------------------

# Shortage risk (in whole percent) at or above which each warning shows.
HIGH_RISK_PERCENT = 50
SOME_RISK_PERCENT = 20

HIGH_RISK_MESSAGE = "High risk of running out of money"
SOME_RISK_MESSAGE = "Some risk of running out of money"


def add_shortage_warning(projection, forecast):
    """Add the shortage risk and warning (Req 25) to the projection.

    `forecast` is the dict from services.monte_carlo.forecast_months()
    called with the projection's starting_balance and the same number of
    months, or None when there isn't enough history.

    The shortage risk is the share of simulated futures whose balance is
    below $0 at the end of at least one month. It is rounded to a whole
    percent, and the warning is picked from that rounded number, so the
    percentage on the page always matches the warning next to it:

        50% or more   level "high"  red     "High risk of running out of money"
        20% to 49%    level "some"  yellow  "Some risk of running out of money"
        under 20%     level None    no warning

    projection["shortage"] is None when there is no forecast (nothing is
    shown), otherwise a dict:
      risk           share of futures with a shortage, 0 to 1
      percent        risk as a whole percent
      simulations    number of simulated futures
      level          "high", "some" or None
      message        the warning text, or None
      first_bad_month  first month whose bad-case (10th percentile)
                     balance is below $0, the same value as the Low column
                     of the forecast table, or None
      bad_case_balance  that month's bad-case balance, or None
      watch_month    when there is a warning but no month's bad case is
                     below $0 (the risk is spread across months), the
                     month with the most futures below $0; otherwise None
      watch_month_percent  share of futures below $0 in watch_month

    Returns `projection` (changed in place).
    """
    projection["shortage"] = None
    rows = projection["months"]
    if not forecast or not rows or forecast.get("shortage_probability") is None:
        return projection

    bands = forecast["bands"]
    if len(bands) != len(rows):
        raise ValueError(
            "forecast and projection must cover the same number of months."
        )

    risk = forecast["shortage_probability"]
    percent = int(round(risk * 100))
    if percent >= HIGH_RISK_PERCENT:
        level, message = "high", HIGH_RISK_MESSAGE
    elif percent >= SOME_RISK_PERCENT:
        level, message = "some", SOME_RISK_MESSAGE
    else:
        level, message = None, None

    # Same arithmetic as add_confidence_intervals(), so the month named
    # here matches the Low column of the table.
    start = projection["starting_balance"]
    first_bad_month = bad_case_balance = None
    for row, band in zip(rows, bands):
        low = round(start + band["cumulative_low"], 2)
        if low < 0:
            first_bad_month, bad_case_balance = row["label"], low
            break

    watch_month = watch_month_percent = None
    if level and first_bad_month is None:
        by_month = forecast["shortage_by_month"]
        worst = max(range(len(by_month)), key=lambda i: by_month[i])
        watch_month = rows[worst]["label"]
        watch_month_percent = int(round(by_month[worst] * 100))

    projection["shortage"] = {
        "risk": risk,
        "percent": percent,
        "simulations": forecast["simulations"],
        "level": level,
        "message": message,
        "first_bad_month": first_bad_month,
        "bad_case_balance": bad_case_balance,
        "watch_month": watch_month,
        "watch_month_percent": watch_month_percent,
    }
    return projection


# ---- Forecast page data (shared by the page and the PDF report) -----------
# claude is the goat (Aidan 12/13/26) Opus 5.5
def build_forecast_page(transactions, starting_balance=None,
                        months=DEFAULT_MONTHS):
    """Everything the Projections page shows, in one dict.

    Runs project_expenses_and_balance(), the Monte Carlo forecast over the
    same months from the same starting balance, the 80% ranges (Req 21)
    and the shortage warning (Req 25). The Projections page and the PDF
    report (Req 32) both call this, so their numbers always match.

    projection["confidence"] and projection["shortage"] are None when there
    are fewer than MIN_HISTORY_MONTHS months of history.
    """
    transactions = list(transactions)
    projection = project_expenses_and_balance(
        transactions, months=months, starting_balance=starting_balance
    )
    forecast = None
    if projection["has_data"]:
        forecast = forecast_months(
            analyze_monthly(transactions)["months"],
            months=len(projection["months"]),
            starting_balance=projection["starting_balance"],
        )
    add_confidence_intervals(projection, forecast)
    add_shortage_warning(projection, forecast)
    return projection
