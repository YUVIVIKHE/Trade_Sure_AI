"""Reports are rendered only from stored results, so they can be reproduced at any time."""
import csv
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from ..models import Batch, Result

DETAIL_COLUMNS = ("Trade Reference", "Stock", "Reconciliation Status", "Mismatched Fields",
                  "Bank Quantity", "Broker Quantity", "Bank Price", "Broker Price", "Bank Value",
                  "Broker Value", "Value Difference / Financial Exposure", "Priority",
                  "Explanation", "Suggested Action", "Workflow Status",
                  "Latest Verified Exposure", "Latest Verification")
WORKBOOK_COLUMNS = ("Trade Ref", "Stock", "Status", "Field(s) different", "Bank value",
                    "Broker value", "Value difference / at risk (INR)", "Priority",
                    "Explanation", "Suggested action")


def safe(value):
    """Stop spreadsheet programs treating document text as a formula."""
    if isinstance(value, str) and len(value) > 1 and value[0] in "=+-@\t\r":
        return "'" + value
    return value


def label(status: str) -> str:
    return status.replace("_", " ")


def number(value):
    if value in (None, ""):
        return None
    d = Decimal(str(value))
    return int(d) if d == d.to_integral_value() else d


def exposure_text(r: Result) -> str:
    if r.exposure is None:
        return "Not comparable"
    return f"{format(r.exposure.normalize(), 'f')} {r.exposure_currency or ''}".strip()


def detail_row(r: Result, case=None) -> list:
    bank, broker = r.bank_snapshot or {}, r.broker_snapshot or {}
    return [r.trade_ref, r.stock, label(r.status),
            ", ".join(d["field"] for d in r.differences) or "-",
            number(bank.get("quantity")), number(broker.get("quantity")),
            number(bank.get("price")), number(broker.get("price")),
            number(bank.get("trade_value")), number(broker.get("trade_value")),
            exposure_text(r), (r.priority or "None").title(),
            " ".join([r.explanation, *r.financial_flags]), r.suggested_action,
            case.status if case else ("RECONCILED" if r.status == "MATCHED" else "OPEN"),
            (case.reverification or {}).get("exposure") if case else None,
            (case.reverification or {}).get("state") if case else None]


def workbook_row(r: Result, case=None) -> list:
    """The ten-column layout of the approved acceptance workbook."""
    def cell(key):
        values = [d[key] or "" for d in r.differences]
        return ", ".join(f"{v}.0" if d["field"] == "price" and "." not in v else v
                         for d, v in zip(r.differences, values)) or "-"

    inr = r.exposure_currency in (None, "INR")
    return [r.trade_ref, r.stock, label(r.status),
            ", ".join(d["field"] for d in r.differences) or "-", cell("bank_value"),
            cell("broker_value"), number(r.exposure or 0) if inr else exposure_text(r),
            (r.priority or "None").title(), r.explanation, r.suggested_action]


def summary_rows(batch: Batch) -> list[tuple]:
    s = batch.summary
    counts = s["counts"]
    return [("Batch", batch.name), ("Completed (UTC)", batch.completed_at.strftime("%Y-%m-%d %H:%M")),
            ("Rule version", batch.rule_version), ("Total inbound records", s["total_inbound"]),
            ("Total outbound records", s["total_outbound"]),
            *[(label(k), v) for k, v in counts.items()], ("TOTAL RESULT ROWS", s["total_results"]),
            *[(f"{k.title()}-priority exceptions", v) for k, v in s["priorities"].items()],
            *[(f"Financial exposure ({c})", number(v)) for c, v in s["exposure"].items()],
            ("Results with non-comparable currencies", s["not_comparable"]),
            ("Processing success rate (%)", number(s["processing_success_rate"]))]


def xlsx(batch: Batch, results: list[Result], cases: dict[str, object] | None = None) -> bytes:
    cases = cases or {}
    book = Workbook()
    sheet = book.active
    sheet.title = "Summary"
    sheet.append(["Measure", "Count"])
    for name, value in summary_rows(batch):
        sheet.append([name, safe(value)])
    sheet.column_dimensions["A"].width, sheet.column_dimensions["B"].width = 40, 24
    for title, columns, row in (("Expected Report", WORKBOOK_COLUMNS, workbook_row),
                                ("Detailed Results", DETAIL_COLUMNS, detail_row)):
        ws = book.create_sheet(title)
        ws.append(list(columns))
        for r in results:
            ws.append([safe(v) for v in row(r, cases.get(r.id))])
        for index, name in enumerate(columns, start=1):
            letter = ws.cell(1, index).column_letter
            ws.column_dimensions[letter].width = 45 if name.startswith(("Explan", "Suggest")) else 18
        for cells in ws.iter_rows(min_row=2):
            for c in cells:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    for ws in book.worksheets:
        ws.freeze_panes = "A2"
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0F2744")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def csv_bytes(results: list[Result], cases: dict[str, object] | None = None) -> bytes:
    cases = cases or {}
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(DETAIL_COLUMNS)
    writer.writerows([safe(v) for v in detail_row(r, cases.get(r.id))] for r in results)
    return out.getvalue().encode("utf-8-sig")


def pdf(batch: Batch, results: list[Result], title: str, cases: dict[str, object] | None = None) -> bytes:
    cases = cases or {}
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7, leading=9)

    def p(value):
        return Paragraph(escape("" if value is None else str(value)), small)

    def table(rows, widths):
        t = Table([[p(c) for c in row] for row in rows], colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c7d0dd")),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf5")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm,
                            title=title)
    story = [Paragraph(escape(title), styles["Title"]),
             table([("Measure", "Value"), *summary_rows(batch)], [70 * mm, 50 * mm]),
             Spacer(1, 6 * mm)]
    header = ["Ref", "Stock", "Status", "Fields", "Bank value", "Broker value", "Exposure",
              "Priority", "Explanation", "Action", "Workflow", "Verified exposure", "Verification"]
    rows = [header]
    for r in results:
        item = workbook_row(r, cases.get(r.id))
        item[6] = exposure_text(r)
        case = cases.get(r.id)
        verification = (case.reverification or {}) if case else {}
        item.extend([case.status if case else ("RECONCILED" if r.status == "MATCHED" else "OPEN"),
                     verification.get("exposure"), verification.get("state")])
        rows.append(item)
    story.append(table(rows, [w * mm for w in (17, 27, 23, 24, 24, 24, 21, 14, 50, 50, 27, 26, 24)]))
    doc.build(story)
    return out.getvalue()
