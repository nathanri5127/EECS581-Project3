"""
Scenario planner: best case, average case and worst case projections.

Plain-English summary:
  1. Run the normal projection (services.projection) for the "average"
     case: average income and average non-recurring spending.
  2. Look at the user's real months of income and of everyday
     (non-recurring) spending.
       Best case:  income at the 90th percentile of past months and
                   everyday spending at the 10th percentile.
       Worst case: income at the 10th percentile and everyday spending at
                   the 90th percentile.
     With fewer than MIN_HISTORY_MONTHS months of history percentiles say
     very little, so the cases are +/- FALLBACK_SWING around the average.
  3. Re-run the projection for each case. Recurring bills stay exactly
     the same in all three, only income and everyday spending change.
  4. Build the coordinates of a three-line balance chart (inline SVG, like
     services.forecast_chart, so no chart library is needed).

Author: Claude Sonnet 5.5 supervised by Fabrizio Falcon
"""
import numpy as np

from services.forecast_chart import (
    PLOT_LEFT, PLOT_RIGHT, _frame, _short_label, _y_axis, money,
)
from services.monte_carlo import (
    HIGH_PERCENTILE, LOW_PERCENTILE, MIN_HISTORY_MONTHS,
)
from services.projection import DEFAULT_MONTHS, project_expenses_and_balance

# Best/worst swing used when there is too little history for percentiles.
FALLBACK_SWING = 0.10

SCENARIO_ORDER = ("best", "average", "worst")
LABELS = {"best": "Best Case", "average": "Average Case", "worst": "Worst Case"}
# Colors for the chart lines and cards.
COLORS = {"best": "#16a34a", "average": "#2563eb", "worst": "#dc2626"}


def _percentile(values, pct):
    return float(np.percentile(np.array(values, dtype=float), pct))


def scenario_assumptions(average):
    """
    Income and everyday spending per month for each scenario.

    `average` is the result of project_expenses_and_balance. Returns
    {"best": {...}, "average": {...}, "worst": {...}}, each with
    "income", "other_spending" and "basis" ("history" or "swing").
    """
    avg_income = average["monthly_income"]
    avg_spend = average["baseline_monthly_expenses"]
    income_hist = average["income_history"]
    spend_hist = average["other_spending_history"]

    if len(income_hist) >= MIN_HISTORY_MONTHS:
        basis = "history"
        # A skewed history can put a percentile on the "wrong" side of
        # the average, so keep best >= average >= worst.
        best_income = max(_percentile(income_hist, HIGH_PERCENTILE), avg_income)
        worst_income = min(_percentile(income_hist, LOW_PERCENTILE), avg_income)
        best_spend = min(_percentile(spend_hist, LOW_PERCENTILE), avg_spend)
        worst_spend = max(_percentile(spend_hist, HIGH_PERCENTILE), avg_spend)
    else:
        basis = "swing"
        best_income = avg_income * (1 + FALLBACK_SWING)
        worst_income = avg_income * (1 - FALLBACK_SWING)
        best_spend = avg_spend * (1 - FALLBACK_SWING)
        worst_spend = avg_spend * (1 + FALLBACK_SWING)

    def entry(income, spend):
        return {"income": round(income, 2),
                "other_spending": round(spend, 2), "basis": basis}

    return {
        "best": entry(best_income, best_spend),
        "average": entry(avg_income, avg_spend),
        "worst": entry(worst_income, worst_spend),
    }


def balance_chart(scenarios, starting_balance):
    """Three-line balance chart: "Now" plus one point per projected month."""
    labels = ["Now"] + [_short_label(m["label"])
                        for m in scenarios[0]["months"]]
    series = {
        s["key"]: [starting_balance] + [m["end_balance"] for m in s["months"]]
        for s in scenarios
    }
    everything = [v for vals in series.values() for v in vals]
    y, ticks = _y_axis(everything)
    step = (PLOT_RIGHT - PLOT_LEFT) / (len(labels) - 1)
    xs = [round(PLOT_LEFT + i * step, 2) for i in range(len(labels))]

    lines = []
    for s in scenarios:
        vals = series[s["key"]]
        lines.append({
            "key": s["key"],
            "label": s["label"],
            "color": s["color"],
            "path": "M" + " L".join(f"{x},{y(v)}" for x, v in zip(xs, vals)),
            "points": [
                {"x": xs[i + 1], "y": y(vals[i + 1]),
                 "tooltip": f"{s['label']}, {m['label']}: {money(vals[i + 1])}"}
                for i, m in enumerate(s["months"])
            ],
        })

    chart = _frame(y)
    chart.update({
        "ticks": ticks,
        "x_labels": [{"x": x, "label": l} for x, l in zip(xs, labels)],
        "lines": lines,
    })
    return chart


def plan_scenarios(transactions, months=DEFAULT_MONTHS, starting_balance=None):
    """
    Project best, average and worst case balances.

    Returns a dict:
      has_data           False when no transaction had a readable date
      short_history      True when below MIN_HISTORY_MONTHS (cases are +/-10%)
      basis              "history" or "swing" (how best/worst were chosen)
      starting_balance   balance all three cases start from
      default_starting_balance, starting_balance_is_custom
      skipped            rows ignored because of unreadable dates
      scenarios          list of 3 dicts in best, average, worst order:
        key, label, color, income, other_spending, recurring_monthly,
        ending_balance, lowest_balance, lowest_balance_label,
        first_negative_label, difference_vs_average, months
        (the month rows from the projection)
      chart              inline SVG coordinates (None without data)
    """
    average = project_expenses_and_balance(
        transactions, months=months, starting_balance=starting_balance
    )
    result = {
        "has_data": average["has_data"],
        "short_history": average["short_history"],
        "basis": None,
        "starting_balance": average["starting_balance"],
        "default_starting_balance": average["default_starting_balance"],
        "starting_balance_is_custom": average["starting_balance_is_custom"],
        "skipped": average["skipped"],
        "history_months": average["history_months"],
        "scenarios": [],
        "chart": None,
    }
    if not average["has_data"]:
        return result

    assumptions = scenario_assumptions(average)
    result["basis"] = assumptions["average"]["basis"]

    for key in SCENARIO_ORDER:
        a = assumptions[key]
        if key == "average":
            proj = average
        else:
            proj = project_expenses_and_balance(
                transactions, months=months, starting_balance=starting_balance,
                monthly_income=a["income"],
                baseline_monthly_expenses=a["other_spending"],
            )
        recurring = (
            sum(m["recurring_expenses"] for m in proj["months"])
            / len(proj["months"])
        )
        result["scenarios"].append({
            "key": key,
            "label": LABELS[key],
            "color": COLORS[key],
            "income": a["income"],
            "other_spending": a["other_spending"],
            "recurring_monthly": round(recurring, 2),
            "ending_balance": proj["ending_balance"],
            "lowest_balance": proj["lowest_balance"],
            "lowest_balance_label": proj["lowest_balance_label"],
            "first_negative_label": proj["first_negative_label"],
            "months": proj["months"],
        })

    avg_end = average["ending_balance"]
    for s in result["scenarios"]:
        s["difference_vs_average"] = round(s["ending_balance"] - avg_end, 2)

    result["chart"] = balance_chart(result["scenarios"], average["starting_balance"])
    return result
