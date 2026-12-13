"""
Description:
Forecast-based budgeting recommendations (Req 27).

Suggests a monthly spending limit that still works in a bad month, and,
when the user spends more than that, which categories to cut.

Plain-English summary:
  1. Run the same Monte Carlo simulation as the Projections page
     (services.monte_carlo.simulate_scenarios, same seed) and take the
     bad-case (10th percentile) monthly income. That is the spending
     limit: a budget under it still holds up in a slow month.
  2. Compare it to the user's average monthly expenses (Req 15, the same
     number as the Monthly Analysis page).
  3. If expenses are above the limit, the difference is the gap. Recurring
     bills (Req 16) like rent and Netflix are fixed, so they are never
     suggested as cuts. Only flexible spending is: everything else, in
     categories like Dining and Shopping.
  4. Up to 3 flexible categories are picked, largest first. Each one is
     first asked to give up at most half of its monthly average; if that
     doesn't cover the gap, the rest is taken from the same categories.
     The suggested cuts add up to the gap whenever the top 3 categories
     are big enough to cover it.

Categories are read fresh from the transactions on every page load, so
changing a transaction's category on the dashboard (Req 12.1) changes
the suggestions right away.

Dependencies:
- numpy
- services.monthly_analysis (analyze_monthly)
- services.monte_carlo (simulate_scenarios, percentiles, minimum history)
- services.recurring_analysis (find_recurring_expenses, normalize_description)
- services.analysis_utils (transactions_to_frame)

Programmer: Dillon Figueredo, with Claude Opus 5.5
Date created: 12/13/2026
"""
import numpy as np

from services.analysis_utils import transactions_to_frame
from services.monte_carlo import (
    LOW_PERCENTILE,
    MIN_HISTORY_MONTHS,
    simulate_scenarios,
)
from services.monthly_analysis import analyze_monthly
from services.recurring_analysis import (
    find_recurring_expenses,
    normalize_description,
)

# Same settings as forecast_months(), so the limit comes from the same
# simulated futures as the Projections page.
SIMULATED_MONTHS = 6
SIMULATIONS = 10_000
SEED = 7

MAX_SUGGESTIONS = 3

# First pass: ask each category for at most this share of its average.
FIRST_PASS_SHARE = 0.5

# Never suggested as cuts, even when a bill in them wasn't detected as
# recurring (for example rent with only two months of history).
FIXED_CATEGORIES = {"Rent", "Utilities"}

# Not spending you can cut: money moved between accounts, and spending
# with no category (there is nothing specific to tell the user to cut).
NOT_CUTTABLE = {"Transfers", "Income", "Uncategorized"}


def _cents(value):
    return int(round(float(value) * 100))


def _dollars(cents):
    return round(cents / 100, 2)


def bad_case_income(history):
    """Bad-case (10th percentile) monthly income from the simulation.

    `history` is the "months" list from analyze_monthly. Every simulated
    month's income is a real past month's income picked at random, so
    this is the income of a slow month.
    """
    simulated_income, _ = simulate_scenarios(
        history, months=SIMULATED_MONTHS, n=SIMULATIONS, seed=SEED
    )
    return round(float(np.percentile(simulated_income, LOW_PERCENTILE)), 2)


def flexible_spending(transactions, history_months):
    """Average monthly flexible spending per category, largest first.

    Flexible means: an expense that is not a recurring bill (Req 16) and
    whose category isn't fixed (Rent, Utilities) or uncuttable
    (Transfers, Uncategorized).

    Returns (categories, uncategorized_monthly, recurring_bills):
      categories           list of {"category", "monthly"}, largest first
      uncategorized_monthly  average monthly Uncategorized spending that
                           isn't recurring, so the page can suggest
                           categorizing it
      recurring_bills      the recurring items that were left out
    """
    recurring = find_recurring_expenses(transactions)["items"]
    recurring_keys = {
        normalize_description(item["description"]) for item in recurring
    }

    df, _ = transactions_to_frame(transactions)
    if df.empty or history_months < 1:
        return [], 0.0, recurring

    expenses = df[df["amount"] < 0].copy()
    expenses["key"] = expenses["description"].map(normalize_description)
    expenses = expenses[~expenses["key"].isin(recurring_keys)]

    totals = (-expenses.groupby("category")["amount"].sum()).to_dict()
    uncategorized = round(totals.get("Uncategorized", 0.0) / history_months, 2)

    categories = []
    for category, total in totals.items():
        if category in FIXED_CATEGORIES or category in NOT_CUTTABLE:
            continue
        monthly = round(total / history_months, 2)
        if monthly > 0:
            categories.append({"category": category, "monthly": monthly})

    # Largest first; ties broken by name so the order never jumps around.
    categories.sort(key=lambda c: (-c["monthly"], c["category"]))
    return categories, uncategorized, recurring


def suggest_cuts(categories, gap):
    """Split `gap` (dollars per month) across up to 3 categories.

    `categories` is the list from flexible_spending(), largest first.
    Works in whole cents so the cuts add up to the gap exactly.

    Returns a list of {"category", "monthly", "cut", "new_monthly"},
    only for categories that are asked to cut something.
    """
    remaining = _cents(gap)
    picked = [dict(c) for c in categories[:MAX_SUGGESTIONS]]
    cuts = [0] * len(picked)

    # Pass 1: at most half of each category. Pass 2: the rest of it.
    for share in (FIRST_PASS_SHARE, 1.0):
        for i, c in enumerate(picked):
            if remaining <= 0:
                break
            room = int(_cents(c["monthly"]) * share) - cuts[i]
            take = min(room, remaining)
            if take > 0:
                cuts[i] += take
                remaining -= take

    suggestions = []
    for c, cut in zip(picked, cuts):
        if cut > 0:
            suggestions.append({
                "category": c["category"],
                "monthly": c["monthly"],
                "cut": _dollars(cut),
                "new_monthly": _dollars(_cents(c["monthly"]) - cut),
            })
    return suggestions


def recommend_budget(transactions):
    """Build the Req 27 budgeting recommendations for the Budget page.

    `transactions` is any list of objects with .date, .description,
    .amount and .category (Transaction rows or simple test objects).

    Returns a dict:
      has_data           False when there are no readable transactions
      enough_history     False with fewer than MIN_HISTORY_MONTHS months
      history_months     months of history used
      spending_limit     bad-case monthly income (the recommended limit)
      average_income     average monthly income (for comparison)
      average_expenses   average monthly expenses (Req 15)
      on_track           True when average expenses are at or under the limit
      gap                how far expenses are over the limit (0 if on track)
      suggestions        list from suggest_cuts() (empty if on track)
      suggested_total    sum of the suggested cuts
      fully_covered      True when the suggestions cover the whole gap
      uncovered          the part of the gap the suggestions can't cover
      flexible           every flexible category with its monthly average
      recurring_bills    recurring bills left out of the cuts
      recurring_monthly  their total monthly cost
      uncategorized_monthly  non-recurring Uncategorized spending per month
    """
    analysis = analyze_monthly(transactions)
    history = analysis["months"]

    result = {
        "has_data": bool(history),
        "enough_history": len(history) >= MIN_HISTORY_MONTHS,
        "history_months": len(history),
        "spending_limit": None,
        "average_income": round(float(analysis["average_income"]), 2),
        "average_expenses": round(float(analysis["average_expenses"]), 2),
        "on_track": None,
        "gap": 0.0,
        "suggestions": [],
        "suggested_total": 0.0,
        "fully_covered": True,
        "uncovered": 0.0,
        "flexible": [],
        "recurring_bills": [],
        "recurring_monthly": 0.0,
        "uncategorized_monthly": 0.0,
    }
    if not result["enough_history"]:
        return result

    limit = bad_case_income(history)
    average_expenses = result["average_expenses"]
    gap_cents = max(_cents(average_expenses) - _cents(limit), 0)

    flexible, uncategorized, recurring = flexible_spending(
        transactions, len(history)
    )
    suggestions = suggest_cuts(flexible, _dollars(gap_cents)) if gap_cents else []
    suggested_cents = sum(_cents(s["cut"]) for s in suggestions)

    result.update({
        "spending_limit": limit,
        "on_track": gap_cents == 0,
        "gap": _dollars(gap_cents),
        "suggestions": suggestions,
        "suggested_total": _dollars(suggested_cents),
        "fully_covered": suggested_cents >= gap_cents,
        "uncovered": _dollars(max(gap_cents - suggested_cents, 0)),
        "flexible": flexible,
        "recurring_bills": recurring,
        "recurring_monthly": round(
            sum(item["monthly_cost"] for item in recurring), 2
        ),
        "uncategorized_monthly": uncategorized,
    })
    return result
