"""
Description:
Forecast report as a PDF (Req 32).

Responsibilities:
- Gather everything the report shows, from the same functions the web
  pages use, so the PDF numbers match the pages
- Draw the PDF: date, income stability score, the 6-month forecast table
  with 80% ranges, the forecast chart, any shortage warning, the
  emergency fund target and the budgeting recommendations

Dependencies:
- reportlab (pure Python, installs with pip; no system libraries needed,
  unlike WeasyPrint, which needs GTK/Pango and is hard to set up on Windows)
- services.projection (build_forecast_page)
- services.monthly_analysis, services.income_stability,
  services.emergency_fund, services.budgeting
- services.forecast_chart (nice_ticks, money_label) for the chart axis

How it works:
  1. build_report() runs the same code as the Projections, Monthly
     Analysis and Budget pages for the logged-in user's transactions.
  2. render_report_pdf() lays the results out with ReportLab and returns
     the PDF as bytes. The route sends them as runway-report-YYYY-MM-DD.pdf.

Money is written the same way as on the Projections page (-$1234.50), so
values can be compared side by side.
"""
# shoutout to Claude for the emergency fixes (Aidan 12/13/2026) Opus 5.5
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, PolyLine, Polygon, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from services.budgeting import recommend_budget
from services.emergency_fund import emergency_fund_target
from services.forecast_chart import money_label, nice_ticks
from services.income_stability import income_stability
from services.monte_carlo import MIN_HISTORY_MONTHS
from services.monthly_analysis import analyze_monthly
from services.projection import build_forecast_page

# The same sentence the other pages show without enough history (Req 19).
NOT_ENOUGH_HISTORY_MESSAGE = (
    f"At least {MIN_HISTORY_MONTHS} months of transactions are needed "
    "for a forecast."
)

# Colors, matching the web pages.
BLUE = colors.HexColor("#2563eb")
BAND = colors.HexColor("#bfdbfe")
GREY = colors.HexColor("#64748b")
LIGHT = colors.HexColor("#f1f5f9")
RED_BG, RED_TEXT = colors.HexColor("#fee2e2"), colors.HexColor("#991b1b")
YELLOW_BG, YELLOW_TEXT = colors.HexColor("#fef9c3"), colors.HexColor("#854d0e")


def report_filename(today):
    """runway-report-YYYY-MM-DD.pdf"""
    return f"runway-report-{today.isoformat()}.pdf"


def money(value):
    """-1234.5 -> "-$1234.50", the same format as the Projections page."""
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):.2f}"


# ---- 1. gather the data ---------------------------------------------------

def build_report(transactions, starting_balance=None, today=None,
                 username=""):
    """Collect everything the report shows.

    `transactions` must already be only the logged-in user's rows; the
    route filters by user id. `starting_balance` is the number from the
    Projections page box (None = dashboard balance), so the PDF matches
    what the user was looking at.

    Returns a dict:
      available     False without enough history (no PDF is made)
      message       the Req 19 message when not available
      date          the report date
      username      shown under the title
      projection    from build_forecast_page (table, ranges, shortage)
      stability     from income_stability
      emergency_fund  from emergency_fund_target
      budget        from recommend_budget
    """
    transactions = list(transactions)
    today = today or date.today()
    projection = build_forecast_page(
        transactions, starting_balance=starting_balance
    )
    report = {
        "available": projection["confidence"] is not None,
        "message": NOT_ENOUGH_HISTORY_MESSAGE,
        "date": today,
        "username": username,
        "projection": projection,
        "stability": None,
        "emergency_fund": None,
        "budget": None,
    }
    if not report["available"]:
        return report

    analysis = analyze_monthly(transactions)
    stability = income_stability(analysis["months"])
    report["stability"] = stability
    report["emergency_fund"] = emergency_fund_target(
        analysis["average_expenses"], stability["label"]
    )
    report["budget"] = recommend_budget(transactions)
    return report


# ---- 2. draw the PDF ------------------------------------------------------

def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "title", parent=base["Title"], fontSize=20, spaceAfter=4,
            alignment=0),
        "subtitle": ParagraphStyle(
            "subtitle", parent=base["Normal"], textColor=GREY, spaceAfter=10),
        "h2": ParagraphStyle(
            "h2", parent=base["Heading2"], fontSize=13, spaceBefore=12,
            spaceAfter=6, textColor=colors.HexColor("#0f172a")),
        "body": ParagraphStyle(
            "body", parent=base["Normal"], fontSize=10, leading=14),
        "small": ParagraphStyle(
            "small", parent=base["Normal"], fontSize=8.5, leading=11.5,
            textColor=GREY),
        "big": ParagraphStyle(
            "big", parent=base["Normal"], fontSize=11, leading=15,
            spaceBefore=6),
        "cell": ParagraphStyle(
            "cell", parent=base["Normal"], fontSize=8.5, leading=10.5),
        "num": ParagraphStyle(
            "num", parent=base["Normal"], fontSize=8.5, leading=10.5,
            alignment=TA_RIGHT),
    }


def _table(rows, widths, header_bg=BLUE, number_columns=()):
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), header_bg),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for col in number_columns:
        style.append(("ALIGN", (col, 0), (col, -1), "RIGHT"))
    table.setStyle(TableStyle(style))
    return table


def _summary(report, s):
    projection = report["projection"]
    stability = report["stability"]
    shortage = projection["shortage"]
    cells = [
        ("Starting balance", money(projection["starting_balance"])),
        ("Income stability", f"{stability['score']} / 100 ({stability['label']})"),
        ("Shortage risk", f"{shortage['percent']}%"),
        ("Typical balance in " + projection["confidence"]["label"],
         money(projection["confidence"]["typical"])),
    ]
    top = [Paragraph(f"<font color='#64748b'>{escape(label)}</font>", s["cell"])
           for label, _ in cells]
    bottom = [Paragraph(f"<b><font size=13>{escape(value)}</font></b>", s["body"])
              for _, value in cells]
    table = Table([top, bottom], colWidths=[1.75 * inch] * 4)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("LINEAFTER", (0, 0), (-2, -1), 0.5, colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _shortage_box(shortage, months, s):
    """The Req 25 warning, colored like the page, or None."""
    if not shortage["level"]:
        return None
    text = (
        f"<b>{escape(shortage['message'])}</b><br/>"
        f"In {shortage['percent']}% of {shortage['simulations']:,} simulated "
        f"futures, your balance drops below $0 at least once in the next "
        f"{months} months."
    )
    if shortage["first_bad_month"]:
        text += (
            f" In a bad case (the worst 1 in 10 futures), it first goes below "
            f"$0 in <b>{escape(shortage['first_bad_month'])}</b> "
            f"({money(shortage['bad_case_balance'])})."
        )
    elif shortage["watch_month"]:
        text += (
            f" The month most likely to dip below $0 is "
            f"<b>{escape(shortage['watch_month'])}</b> "
            f"({shortage['watch_month_percent']}% of futures)."
        )
    high = shortage["level"] == "high"
    bg, fg = (RED_BG, RED_TEXT) if high else (YELLOW_BG, YELLOW_TEXT)
    style = ParagraphStyle("warn", parent=s["body"], textColor=fg)
    box = Table([[Paragraph(text, style)]], colWidths=[7 * inch])
    box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 1.5, fg),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
    ]))
    return box


def _forecast_table(projection, s):
    header = ["Month", "Income", "Expenses", "Net", "Ending\nBalance",
              "Low (80%)", "Typical", "High (80%)"]
    rows = [header]
    for m in projection["months"]:
        rows.append([
            m["label"],
            money(m["income"]),
            money(-m["total_expenses"]),
            money(m["net"]),
            money(m["end_balance"]),
            money(m["balance_low"]),
            money(m["balance_typical"]),
            money(m["balance_high"]),
        ])
    table = _table(
        rows,
        [1.05 * inch] + [0.85 * inch] * 4 + [0.8 * inch] * 3,
        number_columns=range(1, 8),
    )
    extra = [("BACKGROUND", (5, 1), (7, -1), colors.HexColor("#e0e7ff"))]
    for r, m in enumerate(projection["months"], start=1):
        for c, key in ((3, "net"), (4, "end_balance"), (5, "balance_low"),
                       (6, "balance_typical"), (7, "balance_high")):
            if m[key] < 0:
                extra.append(("TEXTCOLOR", (c, r), (c, r), colors.red))
    table.setStyle(TableStyle(extra))
    return table


def forecast_chart_drawing(projection, width=7 * inch, height=2.9 * inch):
    """Req 20 chart: typical balance line, shaded 80% band, dashed $0 line.

    Points are "Now" (the starting balance) plus one per forecast month,
    the same numbers as the table's Low, Typical and High columns.
    """
    rows = projection["months"]
    start = projection["starting_balance"]
    labels = ["Now"] + [
        m["label"].split(" ")[0][:3] + " " + m["label"].split(" ")[-1][2:]
        if " " in m["label"] else m["label"]
        for m in rows
    ]
    lows = [start] + [m["balance_low"] for m in rows]
    mids = [start] + [m["balance_typical"] for m in rows]
    highs = [start] + [m["balance_high"] for m in rows]

    left, right, bottom, top = 58, width - 12, 34, height - 10
    ticks = nice_ticks(min(min(lows), 0), max(max(highs), 0))
    lo, hi = ticks[0], ticks[-1]

    def y(v):
        return bottom + (v - lo) / (hi - lo) * (top - bottom)

    step = (right - left) / (len(labels) - 1)
    xs = [left + i * step for i in range(len(labels))]

    d = Drawing(width, height)
    for t in ticks:
        d.add(Line(left, y(t), right, y(t), strokeColor=colors.HexColor("#e2e8f0"),
                   strokeWidth=0.5))
        d.add(String(left - 6, y(t) - 3, money_label(t), fontName="Helvetica",
                     fontSize=7.5, fillColor=GREY, textAnchor="end"))
    band = []
    for x, v in zip(xs, highs):
        band += [x, y(v)]
    for x, v in zip(reversed(xs), reversed(lows)):
        band += [x, y(v)]
    d.add(Polygon(band, fillColor=BAND, strokeColor=None, strokeWidth=0))
    d.add(Line(left, y(0), right, y(0), strokeColor=colors.HexColor("#dc2626"),
               strokeWidth=1, strokeDashArray=[4, 3]))
    d.add(String(right, y(0) + 3, "$0", fontName="Helvetica", fontSize=7.5,
                 fillColor=colors.HexColor("#dc2626"), textAnchor="end"))
    line = []
    for x, v in zip(xs, mids):
        line += [x, y(v)]
    d.add(PolyLine(line, strokeColor=BLUE, strokeWidth=2))
    for x, label in zip(xs, labels):
        d.add(String(x, bottom - 14, label, fontName="Helvetica", fontSize=7.5,
                     fillColor=GREY, textAnchor="middle"))
    d.add(Line(left, bottom, right, bottom, strokeColor=GREY, strokeWidth=0.5))

    # Legend
    lx, ly = left, 6
    d.add(Line(lx, ly + 3, lx + 18, ly + 3, strokeColor=BLUE, strokeWidth=2))
    d.add(String(lx + 22, ly, "Typical balance", fontName="Helvetica",
                 fontSize=7.5, fillColor=GREY))
    d.add(Polygon([lx + 100, ly, lx + 118, ly, lx + 118, ly + 7, lx + 100, ly + 7],
                  fillColor=BAND, strokeColor=None))
    d.add(String(lx + 122, ly, "80% range (Low to High)", fontName="Helvetica",
                 fontSize=7.5, fillColor=GREY))
    d.add(Line(lx + 240, ly + 3, lx + 258, ly + 3,
               strokeColor=colors.HexColor("#dc2626"), strokeDashArray=[4, 3]))
    d.add(String(lx + 262, ly, "$0", fontName="Helvetica", fontSize=7.5,
                 fillColor=GREY))
    return d


def _emergency_fund(fund, s):
    return [
        Paragraph(
            f"Keep <b>{money(fund['target'])}</b> saved for emergencies: "
            f"{fund['months']} months of your average expenses "
            f"({money(fund['average_monthly_expenses'])} a month).",
            s["big"]),
        Paragraph(
            f"Your income is <b>{escape(fund['stability_label'])}</b>, so "
            f"{fund['months']} months are recommended (Stable 3, Moderate 6, "
            f"Volatile 9).", s["small"]),
    ]


def _budget(budget, s):
    parts = [Paragraph(
        f"Recommended monthly spending limit: <b>{money(budget['spending_limit'])}</b> "
        f"(your income in a slow month, the bad case in the simulation). "
        f"You spend {money(budget['average_expenses'])} a month on average.",
        s["body"])]
    if budget["on_track"]:
        parts.append(Paragraph(
            "Your average spending is under the limit, so your current budget "
            "is on track.", s["big"]))
        return parts

    parts.append(Paragraph(
        f"You spend <b>{money(budget['gap'])}</b> a month more than the limit.",
        s["big"]))
    if budget["suggestions"]:
        rows = [["Category", "Average per month", "Suggested cut", "New monthly"]]
        for c in budget["suggestions"]:
            rows.append([
                Paragraph(escape(c["category"]), s["cell"]),
                money(c["monthly"]), money(c["cut"]), money(c["new_monthly"]),
            ])
        parts.append(Spacer(1, 4))
        parts.append(_table(rows, [2.2 * inch, 1.5 * inch, 1.5 * inch, 1.5 * inch],
                            number_columns=(1, 2, 3)))
    if not budget["fully_covered"]:
        parts.append(Paragraph(
            f"Cuts to flexible spending cover {money(budget['suggested_total'])} "
            f"of the gap; {money(budget['uncovered'])} a month would have to "
            f"come from fixed bills or more income.", s["small"]))
    parts.append(Paragraph(
        "Recurring bills such as rent are not suggested as cuts.", s["small"]))
    return parts


def render_report_pdf(report):
    """Draw the report from build_report() and return the PDF bytes."""
    if not report["available"]:
        raise ValueError(report["message"])

    s = _styles()
    projection = report["projection"]
    confidence = projection["confidence"]
    months = len(projection["months"])
    today = report["date"]

    story = [
        Paragraph("Runway Forecast Report", s["title"]),
        Paragraph(
            f"{today.strftime('%B')} {today.day}, {today.year}"
            + (f" &middot; Prepared for {escape(report['username'])}"
               if report["username"] else ""),
            s["subtitle"]),
        _summary(report, s),
    ]

    warning = _shortage_box(projection["shortage"], months, s)
    if warning is not None:
        story += [Spacer(1, 10), warning]

    story += [
        Paragraph(f"{months}-Month Forecast", s["h2"]),
        _forecast_table(projection, s),
        Paragraph(f"<b>{escape(confidence['summary'])}</b>", s["big"]),
        Paragraph(
            f"<b>What the range means:</b> we simulated "
            f"{confidence['simulations']:,} possible futures, each built from "
            f"random months of your own past income and spending. In "
            f"{confidence['in_ten']} out of 10, the balance at the end of the "
            f"month landed between Low and High. Typical is the middle result. "
            f"Ending Balance is a single estimate that assumes an average month "
            f"every month.", s["small"]),
        KeepTogether([
            Paragraph("Forecast Chart", s["h2"]),
            forecast_chart_drawing(projection),
        ]),
        KeepTogether([Paragraph("Emergency Fund", s["h2"])]
                     + _emergency_fund(report["emergency_fund"], s)),
        KeepTogether([Paragraph("Budgeting Recommendations", s["h2"])]
                     + _budget(report["budget"], s)),
        Spacer(1, 14),
        Paragraph(
            "Made by Runway from your uploaded bank transactions. Forecasts are "
            "estimates based on your past months, not financial advice.",
            s["small"]),
    ]

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter,
        leftMargin=0.75 * inch, rightMargin=0.75 * inch,
        topMargin=0.7 * inch, bottomMargin=0.7 * inch,
        title=f"Runway Forecast Report {today.isoformat()}",
        author="Runway",
    )

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(GREY)
        canvas.drawString(0.75 * inch, 0.45 * inch,
                          f"Runway Forecast Report - {today.isoformat()}")
        canvas.drawRightString(letter[0] - 0.75 * inch, 0.45 * inch,
                               f"Page {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
