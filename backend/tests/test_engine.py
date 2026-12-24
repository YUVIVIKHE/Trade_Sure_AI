import io
from copy import copy
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import openpyxl
import pytest
import xlwt

from app.engine import matching as m
from app.engine.normalize import INVALID, NEEDS_REVIEW, isin_check_digit_ok, normalize, parse_decimal
from app.engine.rules import FieldRule, RuleConfig
from app.extraction.pipeline import BANK_RECORD, BROKER_CONFIRMATION, classify, standardize
from app.extraction.readers import ExtractionError, extract

FIXTURES = Path(__file__).parent / "fixtures"
FORMATS = [("xlsx", "xlsx"), ("csv", "csv"), ("pdf", "pdf"), ("xlsx", "docx"), ("xls", "xls")]
COMPARED = ("trade_ref", "side", "stock", "isin", "quantity", "price", "currency",
            "trade_value", "counterparty", "trade_date", "settlement_date")


def load(direction: str, kind: str) -> list[m.Record]:
    return list(_load(direction, kind)) if "scanned" not in kind else [copy(r) for r in _load(direction, kind)]


def as_xls(source: Path) -> bytes:
    """The sample XLSX rewritten as a legacy binary workbook, keeping native date and number cells."""
    out = xlwt.Workbook()
    dates = xlwt.easyxf(num_format_str="DD-MM-YYYY")
    for sheet in openpyxl.load_workbook(source, data_only=True):
        target = out.add_sheet(sheet.title)
        for r, row in enumerate(sheet.iter_rows(values_only=True)):
            for c, value in enumerate(row):
                if value is not None:
                    target.write(r, c, value, dates) if isinstance(value, date) else target.write(r, c, value)
    buffer = io.BytesIO()
    out.save(buffer)
    return buffer.getvalue()


@lru_cache
def _load(direction: str, kind: str) -> tuple[m.Record, ...]:
    stem = "inbound_broker" if direction == "inbound" else "outbound_bank"
    name = f"{stem}_{kind}" if kind.startswith("scanned") else f"{stem}.{kind}"
    data = as_xls(FIXTURES / f"{stem}.xlsx") if kind == "xls" else (FIXTURES / name).read_bytes()
    result = extract(name.rsplit(".", 1)[1], data)
    records = []
    for i, raw in enumerate(result.records):
        n = standardize(raw, result.method, {}, 75)
        record = m.Record(id=f"{direction}-{i}", status=n.status, **n.values)
        record.flagged = {issue.field for issue in n.issues}
        records.append(record)
    return tuple(records)


def expected_rows():
    sheet = openpyxl.load_workbook(FIXTURES / "Expected_Results.xlsx")["Expected Report"]
    return [list(r) for r in sheet.iter_rows(min_row=2, values_only=True) if r[0]]


def actual_rows(results):
    """Projects engine results onto the workbook's ten columns."""
    rows = []
    for r in results:
        def cell(attr):
            values = [getattr(d, attr) for d in r.differences]
            # the workbook writes money fields with one decimal place
            values = [f"{v}.0" if d.field == "price" and "." not in v else v
                      for d, v in zip(r.differences, values)]
            return ", ".join(values) if values else "-"
        rows.append([r.trade_ref, r.stock, r.status.replace("_", " "),
                     ", ".join(r.mismatched_fields) or "-", cell("bank_value"),
                     cell("broker_value"), r.exposure or Decimal(0),
                     (r.priority or "None").title(), r.explanation, r.suggested_action])
    return rows


@pytest.mark.parametrize("inbound_kind,outbound_kind", FORMATS)
def test_acceptance_workbook(inbound_kind, outbound_kind):
    results = m.reconcile(load("inbound", inbound_kind), load("outbound", outbound_kind))
    actual, expected = actual_rows(results), expected_rows()
    assert len(actual) == len(expected) == 13
    for got, want in zip(actual, expected):
        assert got == want, f"{want[0]}: {got} != {want}"


def test_summary_counts_and_exposure():
    inbound, outbound = load("inbound", "xlsx"), load("outbound", "xlsx")
    summary = m.summarize(m.reconcile(inbound, outbound), len(inbound), len(outbound))
    assert (summary["total_inbound"], summary["total_outbound"]) == (12, 11)
    assert summary["counts"] == {"MATCHED": 3, "MISMATCH": 7, "DUPLICATE": 1, "MISSING_IN_BANK": 1,
                                 "MISSING_FROM_BROKER": 1, "PENDING_REVIEW": 0, "PROCESSING_ERROR": 0}
    assert summary["priorities"] == {"HIGH": 7, "MEDIUM": 2, "LOW": 1}
    assert summary["exposure"] == {"INR": "1431300"}
    assert summary["processing_success_rate"] == "100"
    assert summary["not_comparable"] == 1  # TRD010: currencies differ


def rec(i, **kw):
    base = dict(trade_ref="T1", side="BUY", isin="INE009A01021", quantity=Decimal(10),
                price=Decimal("400.00"), currency="INR", counterparty="B", stock="S")
    base.update(kw)
    return m.Record(id=i, **base)


@pytest.mark.parametrize("price,status", [("400.004", m.MATCHED), ("400.01", m.MATCHED),
                                          ("399.99", m.MATCHED), ("400.0100001", m.MISMATCH)])
def test_price_tolerance_boundary(price, status):
    assert m.reconcile([rec("i", price=Decimal(price))], [rec("o")])[0].status == status


def test_tolerance_is_configurable():
    rules = RuleConfig()
    rules.fields["price"] = FieldRule(mode="tolerance", tolerance=Decimal("1"))
    assert m.reconcile([rec("i", price=Decimal("400.5"))], [rec("o")], rules)[0].status == m.MATCHED


def test_currency_mismatch_has_no_money_difference():
    r = m.reconcile([rec("i", currency="USD", price=Decimal(500))], [rec("o")])[0]
    assert r.exposure is None and r.priority == "HIGH"
    assert set(r.mismatched_fields) == {"currency", "price"}


def test_conflicting_duplicates_are_not_picked_arbitrarily():
    r = m.reconcile([rec("a"), rec("b", quantity=Decimal(11))], [rec("o")])
    assert [x.status for x in r] == [m.PENDING_REVIEW]
    assert set(r[0].related_ids) == {"a", "b", "o"} and r[0].broker is None and r[0].priority == "HIGH"


def test_outbound_duplicate_is_separate():
    r = m.reconcile([rec("i")], [rec("a"), rec("b")])
    assert [x.status for x in r] == [m.MATCHED, m.DUPLICATE]


def test_inconsistent_trade_value_blocks_confirmation():
    r = m.reconcile([rec("i", trade_value=Decimal(1))], [rec("o")])[0]
    assert r.status == m.PENDING_REVIEW and r.financial_flags and not r.differences


def test_high_value_threshold_is_inclusive():
    r = m.reconcile([rec("i", quantity=Decimal(135))], [rec("o")])[0]  # 125 x 400 = 50,000
    assert r.exposure == Decimal("50000.00") and r.priority == "HIGH"


def test_invalid_and_unreferenced_records_are_reported_not_dropped():
    results = m.reconcile([rec("i", status=INVALID), rec("x", trade_ref=None)], [rec("o")])
    assert [r.status for r in results] == [m.PROCESSING_ERROR] * 2


def test_needs_review_is_never_silently_matched():
    assert m.reconcile([rec("i", status=NEEDS_REVIEW)], [rec("o")])[0].status == m.PENDING_REVIEW


RAW = dict(trade_ref=" trd001 ", trade_date="23/12/2026", settlement_date="24-Dec-2026",
           side="bought", stock="Infosys  Ltd", isin="ine009a01021", quantity="1,00,000",
           price="1600.125", currency="Rs.", trade_value="160012500", counterparty="X")


def test_normalization():
    n = normalize(RAW, {"x": "Broker X"})
    v = n.values
    assert n.status == "VALID", n.issues
    assert (v["trade_ref"], v["side"], v["currency"], v["isin"]) == ("TRD001", "BUY", "INR", "INE009A01021")
    assert v["quantity"] == Decimal("100000") and v["price"] == Decimal("1600.125")
    assert v["trade_date"].isoformat() == "2026-12-23" and v["stock"] == "Infosys Ltd"
    assert v["counterparty"] == "Broker X"


@pytest.mark.parametrize("field,value,status", [
    ("price", "1,5", INVALID), ("price", "abc", INVALID), ("quantity", "-5", INVALID),
    ("side", "HOLD", INVALID), ("isin", "123", INVALID), ("trade_date", "31/02/2026", INVALID),
    ("isin", "INE009A01022", NEEDS_REVIEW), ("trade_date", "03/04/2026", NEEDS_REVIEW),
    ("trade_value", "", NEEDS_REVIEW), ("counterparty", None, INVALID)])
def test_bad_values_are_flagged(field, value, status):
    assert normalize({**RAW, field: value}).status == status


def test_float_cells_keep_their_digits():
    assert parse_decimal(400.004) == Decimal("400.004")


def test_sample_isins_pass_check_digit():
    assert all(isin_check_digit_ok(r.isin) for d in ("inbound", "outbound") for r in load(d, "csv"))


DIRECTIONS = (("inbound", 12), ("outbound", 11))


def test_scanned_extraction_has_no_silent_errors():
    """Every value OCR got wrong must be flagged for review; most rows must be clean."""
    for direction, count in DIRECTIONS:
        scanned, truth = load(direction, "scanned.pdf"), load(direction, "xlsx")
        assert len(scanned) == count
        for a, b in zip(scanned, truth):
            wrong = {f for f in COMPARED if getattr(a, f) != getattr(b, f)}
            assert wrong <= a.flagged, (b.trade_ref, wrong, a.flagged)
        assert sum(not r.flagged for r in scanned) >= count // 2


def test_scanned_documents_match_workbook_after_review():
    """Simulates the reviewer: flagged fields are checked against the page and corrected."""
    sides = []
    for direction, _ in DIRECTIONS:
        records = load(direction, "scanned.pdf")
        for record, truth in zip(records, load(direction, "xlsx")):
            for name in record.flagged:
                setattr(record, name, getattr(truth, name))
            record.status = "VALID"
        sides.append(records)
    assert actual_rows(m.reconcile(*sides)) == expected_rows()


def test_classification():
    assert classify(extract("docx", (FIXTURES / "inbound_broker.docx").read_bytes()).text) == BROKER_CONFIRMATION
    assert classify(extract("docx", (FIXTURES / "outbound_bank.docx").read_bytes()).text) == BANK_RECORD
    assert classify("Trades") is None


@pytest.mark.parametrize("ext,data", [("pdf", b"nope"), ("xlsx", b"PK\x03\x04junk"), ("exe", b"MZ"),
                                      ("csv", b""), ("csv", b"a,b\n1,2"), ("pdf", b"%PDF-1.7 garbage")])
def test_bad_files_are_rejected(ext, data):
    with pytest.raises(ExtractionError):
        extract(ext, data)
