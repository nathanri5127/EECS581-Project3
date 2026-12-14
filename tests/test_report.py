"""
Tests for Req 32 - Export Forecast Report to PDF (TC-PDF-1 to TC-PDF-3),
plus the emergency fund target the report shows (part of Req 26).
"""
# claude my beloved (Audan 12./13/2026) Opus 5.5
import base64
import re
import zlib
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from extensions import db
from models.transaction import Transaction
from services.emergency_fund import emergency_fund_target
from services.projection import build_forecast_page
from services.report import (
    NOT_ENOUGH_HISTORY_MESSAGE,
    build_report,
    money,
    render_report_pdf,
    report_filename,
)

TODAY = date(2026, 12, 13)


def pdf_text(data):
    """All text drawn in a PDF made by ReportLab, for checking contents.

    ReportLab writes each page as ASCII85 text around zlib-compressed
    data; strings are drawn as (text) Tj. Good enough for tests, no extra
    PDF library needed.
    """
    assert data.startswith(b"%PDF")
    chunks = []
    for raw in re.findall(rb"stream\r?\n(.*?)\r?\n?endstream", data, re.S):
        raw = raw.strip()
        try:
            if raw.endswith(b"~>"):
                raw = base64.a85decode(raw[:-2])
            chunks.append(zlib.decompress(raw))
        except (ValueError, zlib.error):
            chunks.append(raw)
    text = b"\n".join(chunks).decode("latin-1")
    strings = re.findall(r"\(((?:\\.|[^\\)])*)\)\s*Tj", text)
    return "\n".join(
        re.sub(r"\\(.)", r"\1", s) for s in strings
    )


def tx(day, description, amount, category):
    return SimpleNamespace(date=day, description=description,
                           amount=Decimal(str(amount)), category=category)


def varied_history():
    """Jan-Jun 2026: income that swings, rent, and flexible spending."""
    pay = [800, 3200, 1500, 0, 2600, 1200]
    dining = ["Taco Stand", "Sushi Bar", "Diner", "Pizza Spot", "Deli", "Cafe"]
    shops = ["Target", "Best Buy", "Old Navy", "IKEA", "Walmart", "Kohls"]
    rows = []
    for m in range(1, 7):
        if pay[m - 1]:
            rows.append(tx(f"2026-{m:02d}-15", "Client payment", pay[m - 1], "Income"))
        rows.append(tx(f"2026-{m:02d}-01", "Apartments Rent", -900, "Rent"))
        rows.append(tx(f"2026-{m:02d}-12", dining[m - 1], -300, "Dining"))
        rows.append(tx(f"2026-{m:02d}-20", shops[m - 1], -250, "Shopping"))
    return rows


# ---- emergency fund target -------------------------------------------------

def test_emergency_fund_moderate_example():
    # TC-FUND-1: $2,000 a month with a Moderate score -> $12,000
    fund = emergency_fund_target(2000, "Moderate")
    assert fund["months"] == 6
    assert fund["target"] == 12000


@pytest.mark.parametrize("label, months", [
    ("Stable", 3), ("Moderate", 6), ("Volatile", 9)])
def test_emergency_fund_months_follow_stability(label, months):
    assert emergency_fund_target(1000, label)["target"] == 1000 * months


def test_emergency_fund_months_can_be_changed():
    assert emergency_fund_target(1500, "Stable", months=4)["target"] == 6000


def test_emergency_fund_rejects_bad_input():
    with pytest.raises(ValueError):
        emergency_fund_target(1000, "Unknown")
    with pytest.raises(ValueError):
        emergency_fund_target(1000, "Stable", months=0)


# ---- report contents ---------------------------------------------------------

def test_filename_has_the_date():
    assert report_filename(TODAY) == "runway-report-2026-12-13.pdf"


def test_report_has_every_section():
    report = build_report(varied_history(), today=TODAY, username="alice")
    assert report["available"]
    text = pdf_text(render_report_pdf(report))

    assert "Runway Forecast Report" in text
    assert "December 13, 2026" in text
    assert "Income stability" in text
    assert f"{report['stability']['score']} / 100" in text
    assert "6-Month Forecast" in text
    assert "Low (80%)" in text and "High (80%)" in text
    assert "Forecast Chart" in text and "Typical balance" in text
    assert "Emergency Fund" in text
    assert money(report["emergency_fund"]["target"]) in text
    assert "Budgeting Recommendations" in text
    assert money(report["budget"]["spending_limit"]) in text


def test_pdf_numbers_match_the_forecast_page():
    # TC-PDF-2: same function as the page, and every table value is in
    # the PDF exactly as the page writes it.
    rows = varied_history()
    page = build_forecast_page(rows, starting_balance=400)
    report = build_report(rows, starting_balance=400, today=TODAY)
    assert report["projection"] == page

    text = pdf_text(render_report_pdf(report))
    for m in page["months"]:
        assert m["label"] in text
        for key in ("income", "net", "end_balance", "balance_low",
                    "balance_typical", "balance_high"):
            assert money(m[key]) in text
    assert f"{page['shortage']['percent']}%" in text


def test_shortage_warning_is_in_the_report():
    report = build_report(varied_history(), starting_balance=0, today=TODAY)
    shortage = report["projection"]["shortage"]
    assert shortage["level"] == "high"
    text = pdf_text(render_report_pdf(report))
    assert "High risk of running out of money" in text
    assert shortage["first_bad_month"] in text


def test_no_warning_when_risk_is_low():
    report = build_report(varied_history(), starting_balance=50_000, today=TODAY)
    text = pdf_text(render_report_pdf(report))
    assert "running out of money" not in text


def test_budget_cuts_are_listed_when_over_the_limit():
    report = build_report(varied_history(), today=TODAY)
    budget = report["budget"]
    assert not budget["on_track"]
    assert budget["suggestions"]
    text = pdf_text(render_report_pdf(report))
    for cut in budget["suggestions"]:
        assert cut["category"] in text
        assert money(cut["cut"]) in text


def test_user_text_is_escaped():
    report = build_report(varied_history(), today=TODAY, username="a<b>&c")
    # ReportLab draws the escaped characters as separate pieces.
    text = pdf_text(render_report_pdf(report)).replace("\n", "")
    assert "Prepared for a<b>&c" in text


def test_no_report_without_enough_history():
    rows = [tx("2026-10-01", "Paycheck", 1000, "Income")]
    report = build_report(rows, today=TODAY)
    assert not report["available"]
    assert report["message"] == (
        "At least 3 months of transactions are needed for a forecast."
    )
    with pytest.raises(ValueError):
        render_report_pdf(report)


# ---- route tests (use the shared fixtures in conftest.py) -------------------

def add_transactions(user, rows):
    for row in rows:
        db.session.add(Transaction(
            user_id=user.id, date=row.date, description=row.description,
            amount=row.amount, category=row.category,
        ))
    db.session.commit()


def test_logged_out_user_cannot_download(client):
    # TC-PDF-3
    response = client.get("/analysis/projection/report.pdf")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_download_has_the_dated_filename(client, make_user, login):
    # TC-PDF-1
    alice = make_user("alice")
    add_transactions(alice, varied_history())
    login(alice)

    response = client.get("/analysis/projection/report.pdf")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    disposition = response.headers["Content-Disposition"]
    assert "attachment" in disposition
    assert f"runway-report-{date.today().isoformat()}.pdf" in disposition
    assert response.data.startswith(b"%PDF")


def test_download_uses_the_entered_starting_balance(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, varied_history())
    login(alice)

    data = client.get(
        "/analysis/projection/report.pdf?starting_balance=12345.67"
    ).data

    assert "$12345.67" in pdf_text(data)


def test_report_only_has_the_logged_in_users_data(client, make_user, login):
    alice = make_user("alice")
    bob = make_user("bob")
    add_transactions(alice, varied_history())
    add_transactions(bob, [tx("2026-06-05", "Lottery win", 98765.43, "Income")])
    login(alice)

    text = pdf_text(client.get("/analysis/projection/report.pdf").data)

    assert "Prepared for alice" in text
    assert "bob" not in text
    assert "98765" not in text


def test_button_enabled_with_enough_history(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, varied_history())
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert 'action="/analysis/projection/report.pdf"' in html
    assert "Download PDF" in html
    assert "disabled" not in html.split("Download PDF")[0].rsplit("<button", 1)[1]


def test_button_disabled_without_enough_history(client, make_user, login):
    alice = make_user("alice")
    add_transactions(alice, [tx("2026-10-01", "Paycheck", 1000, "Income")])
    login(alice)

    html = client.get("/analysis/projection").get_data(as_text=True)

    assert "Download PDF" in html
    assert "<button type=\"button\" disabled" in html
    assert NOT_ENOUGH_HISTORY_MESSAGE.split(" are ")[0] in html
    assert "needed for a forecast." in html

    # Going to the link directly gives no PDF either.
    response = client.get("/analysis/projection/report.pdf")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/analysis/projection")
