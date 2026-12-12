"""
Monte Carlo forecast of the next few months of net cash.

Adapted from the simulation in app/engine.py of runway-planner
(https://github.com/dillonfigueredo2169/runway-planner), Dillon
Figueredo's Hack Midwest project. That engine resamples past weekly pay
and subtracts bills/spending from a starting balance; this version works
on whole months, since that's how the monthly analysis groups data.

Plain-English summary:
  1. Look at the user's past months of income and expenses.
  2. For each future month, pick a random past month's income and,
     separately, a random past month's expenses (like the engine, which
     draws income and spending separately).
  3. Repeat 10,000 times.
  4. Count how often at least one month ends with negative net cash, and
     report typical (median), bad-case (10th percentile), and good-case
     (90th percentile) totals for the whole period.
  5. For each future month, report an 80% confidence interval of the
     running total so far: 80% of simulated futures land between the
     10th and 90th percentile
"""
import calendar

import numpy as np

# Resampling one or two months just replays them, which isn't a forecast.
MIN_HISTORY_MONTHS = 3

# Percentiles for the bad case, typical case, and good case. 10 and 90
# leave 10% of outcomes on each side, so the range between them is an
# 80% confidence interval.
LOW_PERCENTILE = 10
HIGH_PERCENTILE = 90
CONFIDENCE_LEVEL = HIGH_PERCENTILE - LOW_PERCENTILE

def _future_labels(history, months):
    """Name the months after the last month of history, e.g. "January 2027"."""
    last = history[-1]
    # If the history has no year/month, just return "Month 1", "Month 2", etc.
    if "year" not in last or "month" not in last:
        return [f"Month {i + 1}" for i in range(months)]

    labels = []
    year, month = last["year"], last["month"]
    # The last month of history is already in the analysis, so start with the
    # next month.
    for _ in range(months):
        month += 1
        if month > 12:
            month, year = 1, year + 1
        labels.append(f"{calendar.month_name[month]} {year}")
    return labels


def simulate_scenarios(history, months=6, n=10_000, seed=7):
    """
    Req 19.1 / 19.2: draw the simulated income and expenses.

    For every simulated future (row) and every future month (column),
    pick one past month at random and use its total income. Expenses are
    drawn the same way but with their own random picks, so a good income
    month in the past does not drag a cheap month along with it.

    Every simulated value is a real past value, so $0-income months and
    runs of slow months can show up, just like they did before.

    Returns (income, expenses): two NumPy arrays of shape (n, months).
    """
    if months < 1 or n < 1:
        raise ValueError("months and n must be positive.")
    if not history:
        raise ValueError("history must contain at least one month.")

    income = np.array([float(m["income"]) for m in history])
    expenses = np.array([float(m["expenses"]) for m in history])

    rng = np.random.default_rng(seed)

    # One row per simulated future, one column per future month.
    simulated_income = rng.choice(income, size=(n, months))
    simulated_expenses = rng.choice(expenses, size=(n, months))
    return simulated_income, simulated_expenses


def forecast_months(history, months=6, n=10_000, seed=7,
                    starting_balance=None):
    """
    Simulate future months by resampling past monthly income and expenses.

    `history` is a list of dicts with "income" and "expenses" keys (the
    "months" list from services.monthly_analysis.analyze_monthly).
    Expenses are positive magnitudes.

    A fixed seed keeps the numbers stable when the page is refreshed, as
    in runway-planner.

    Returns None if there isn't enough history, otherwise a dict:
        months:                   number of future months simulated
        simulations:              number of simulated futures
        history_months:           how many past months were resampled
        negative_month_probability: share of simulations with at least one
                                  month where expenses exceed income
        typical_total:            median total net over the period
        bad_case_total:           10th percentile total net
        good_case_total:          90th percentile total net
        confidence_level:         width of the intervals, in percent (80)
        shortage_probability:     Req 25, only when starting_balance is
                                  given: share of simulated futures whose
                                  balance (starting_balance + running net)
                                  is below $0 at the end of any month.
                                  None when starting_balance isn't given.
        shortage_by_month:        Req 25, one share per future month: how
                                  many futures are below $0 at the end of
                                  that month (None without a balance)
        intervals:                one dict per future month with
                                  month (1 = next month) and low, median,
                                  high: the 10th, 50th, and 90th
                                  percentiles of total net up to and
                                  including that month
        bands:                    one dict per future month, for charts:
            label:            e.g. "December 2026" (or "Month 1" if the
                              history has no year/month)
            net_low/net_typical/net_high:
                              10th/50th/90th percentile of that month's net
            cumulative_low/cumulative_typical/cumulative_high:
                              10th/50th/90th percentile of total net from
                              now through the end of that month
    """
    if months < 1 or n < 1:
        raise ValueError("months and n must be positive.")

    if len(history) < MIN_HISTORY_MONTHS:
        return None

    simulated_income, simulated_expenses = simulate_scenarios(
        history, months=months, n=n, seed=seed
    )
    monthly_net = simulated_income - simulated_expenses

    any_negative = (monthly_net < 0).any(axis=1)
    total_net = monthly_net.sum(axis=1)

    # Running total after each month, per simulated future. Taking
    # percentiles down each column (axis=0) gives the spread of outcomes
    # after 1 month, 2 months, and so on.
    running_net = monthly_net.cumsum(axis=1)
    low, median, high = np.percentile(
        running_net,
        [LOW_PERCENTILE, 50, HIGH_PERCENTILE],
        axis=0
    )
    intervals = [
        {
            "month": i + 1,
            "low": round(float(low[i]), 2),
            "median": round(float(median[i]), 2),
            "high": round(float(high[i]), 2),
        }
        for i in range(months)
    ]
    # Percentiles per future month (columns), used by the forecast charts.
    # The cumulative percentiles are for the total net from now through
    # the end of that month, which is what the charts show.
    # Co-Authored by Claude code using Opus5.5 on 11/21/26, verified by Aidan
    net_pct = np.percentile(monthly_net, [10, 50, 90], axis=0)
    cumulative_pct = np.percentile(
        monthly_net.cumsum(axis=1),
        [10, 50, 90],
        axis=0
     )

    labels = _future_labels(history, months)
    bands = [
        {
            "label": labels[i],
            "net_low": round(float(net_pct[0, i]), 2),
            "net_typical": round(float(net_pct[1, i]), 2),
            "net_high": round(float(net_pct[2, i]), 2),
            "cumulative_low": round(float(cumulative_pct[0, i]), 2),
            "cumulative_typical": round(float(cumulative_pct[1, i]), 2),
            "cumulative_high": round(float(cumulative_pct[2, i]), 2),
        }
        for i in range(months) 
    ]

    return {
        "bands": bands,
        "months": months,
        "simulations": n,
        "history_months": len(history),
        "negative_month_probability": round(float(any_negative.mean()), 4),
        "typical_total": round(float(np.median(total_net)), 2),
        "bad_case_total": round(float(np.percentile(total_net, LOW_PERCENTILE)), 2),
        "good_case_total": round(float(np.percentile(total_net, HIGH_PERCENTILE)), 2),
        "confidence_level": CONFIDENCE_LEVEL,
        "intervals": intervals,
        **_shortage(running_net, starting_balance),
    }


def _shortage(running_net, starting_balance):
    """Req 25: how often the balance goes below $0.

    Each simulated future's balance at the end of a month is the starting
    balance plus its running net. A future counts as a shortage if that
    balance is below $0 (exactly $0 is not a shortage) in at least one
    month. These need the individual futures, which is why they're worked
    out here instead of from the percentiles.
    """
    if starting_balance is None:
        return {"shortage_probability": None, "shortage_by_month": None}
    below_zero = (float(starting_balance) + running_net) < 0
    return {
        "shortage_probability": round(float(below_zero.any(axis=1).mean()), 4),
        "shortage_by_month": [
            round(float(share), 4) for share in below_zero.mean(axis=0)
        ],
    }
