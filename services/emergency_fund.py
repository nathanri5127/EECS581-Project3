"""
Description:
Emergency fund target (the first part of Req 26).

The target is average monthly expenses (Req 15) times a number of months.
The less steady the income (Req 24), the more months are recommended:

    Stable    3 months
    Moderate  6 months
    Volatile  9 months

The PDF report (Req 32) shows this target. The Req 26 calculator page
(current savings, monthly saving, months to goal) can build on it.

Dependencies:
- none
"""
# Let claude cook here (Aidan, 12/13/26)

RECOMMENDED_MONTHS = {
    "Stable": 3,
    "Moderate": 6,
    "Volatile": 9,
}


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
