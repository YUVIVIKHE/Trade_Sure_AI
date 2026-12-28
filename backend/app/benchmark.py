"""Phase 19: Synthetic deterministic reconciliation & settlement benchmark runner.

Usage: python -m app.benchmark
All metrics are computed strictly from observed execution on labeled synthetic records.
"""
from __future__ import annotations

import json
import time
from datetime import date
from decimal import Decimal

from .engine import matching as m
from .engine.rules import RuleConfig
from .services.settlement import add_business_days, is_business_day


def _rec(id_: str, ref: str, **overrides) -> m.Record:
    base = dict(
        id=id_, trade_ref=ref, trade_date=date(2026, 12, 23),
        settlement_date=date(2026, 12, 24), side="BUY", stock="Synthetic Co",
        isin="INE009A01021", quantity=Decimal("100"), price=Decimal("1500.00"),
        currency="INR", counterparty="Fictional Broker",
    )
    base.update(overrides)
    return m.Record(**base)


def run_benchmarks() -> dict:
    rules = RuleConfig()
    # 1. Standard 1:1 matching suite (12 labeled scenarios)
    standard_cases = [
        ("exact_match", [_rec("b1", "T1")], [_rec("k1", "T1")], m.MATCHED),
        ("price_within_tol", [_rec("b2", "T2", price=Decimal("1500.01"))], [_rec("k2", "T2")], m.MATCHED),
        ("price_mismatch", [_rec("b3", "T3", price=Decimal("1505.00"))], [_rec("k3", "T3")], m.MISMATCH),
        ("qty_mismatch", [_rec("b4", "T4", quantity=Decimal("120"))], [_rec("k4", "T4")], m.MISMATCH),
        ("isin_mismatch", [_rec("b5", "T5", isin="INE467B01029")], [_rec("k5", "T5")], m.MISMATCH),
        ("side_mismatch", [_rec("b6", "T6", side="SELL")], [_rec("k6", "T6")], m.MISMATCH),
        ("ccy_mismatch", [_rec("b7", "T7", currency="USD")], [_rec("k7", "T7")], m.MISMATCH),
        ("date_mismatch", [_rec("b8", "T8", settlement_date=date(2026, 12, 28))], [_rec("k8", "T8")], m.MISMATCH),
        ("missing_bank", [_rec("b9", "T9")], [], m.MISSING_IN_BANK),
        ("missing_broker", [], [_rec("k10", "T10")], m.MISSING_FROM_BROKER),
        ("unreviewed_row", [_rec("b11", "T11", status="NEEDS_REVIEW")], [_rec("k11", "T11")], m.PENDING_REVIEW),
        ("invalid_row", [_rec("b12", "T12", status="INVALID", price=None)], [_rec("k12", "T12")], m.PROCESSING_ERROR),
    ]
    t0 = time.perf_counter()
    std_correct = 0
    false_reconciled = 0
    non_matched = 0
    for _, inbound, outbound, expected in standard_cases:
        got = m.reconcile(inbound, outbound, rules)[0].status
        if got == expected:
            std_correct += 1
        if expected != m.MATCHED:
            non_matched += 1
            if got == m.MATCHED:
                false_reconciled += 1
    std_ms = (time.perf_counter() - t0) * 1000

    # 2. Grouped partial-fill suite
    grouped_cases = [
        ("fills_exact",
         [_rec("gb1", "G1", quantity=Decimal("40"), price=Decimal("100")),
          _rec("gb2", "G1", quantity=Decimal("60"), price=Decimal("100"))],
         [_rec("gk1", "G1", quantity=Decimal("100"), price=Decimal("100"))],
         m.MATCHED),
        ("partial_shortfall",
         [_rec("gb3", "G2", quantity=Decimal("40"), price=Decimal("100"))],
         [_rec("gk2", "G2", quantity=Decimal("60"), price=Decimal("100")),
          _rec("gk3", "G2", quantity=Decimal("40"), price=Decimal("100"))],
         m.MISMATCH),
        ("conflicting_isin_group",
         [_rec("gb4", "G3", quantity=Decimal("50"), isin="INE009A01021"),
          _rec("gb5", "G3", quantity=Decimal("50"), isin="INE467B01029")],
         [_rec("gk4", "G3", quantity=Decimal("100"))],
         m.PENDING_REVIEW),
    ]
    grp_correct = 0
    for _, inbound, outbound, expected in grouped_cases:
        got = m.reconcile_grouped(inbound, outbound, rules)[0].status
        if got == expected:
            grp_correct += 1
        if expected != m.MATCHED and got == m.MATCHED:
            false_reconciled += 1

    # 3. Throughput on 1,000 synthetic trades (500 pairs)
    bulk_in = [_rec(f"bi{i}", f"BULK{i:04d}") for i in range(500)]
    bulk_out = [_rec(f"bo{i}", f"BULK{i:04d}") for i in range(500)]
    t1 = time.perf_counter()
    bulk_res = m.reconcile(bulk_in, bulk_out, rules)
    bulk_ms = (time.perf_counter() - t1) * 1000
    assert len(bulk_res) == 500

    # 4. Calendar arithmetic checks
    holidays = {"2026-12-25"}
    cal_ok = (
        not is_business_day(date(2026, 12, 25), [5, 6], holidays)
        and not is_business_day(date(2026, 12, 26), [5, 6], holidays)
        and add_business_days(date(2026, 12, 24), 1, [5, 6], holidays) == date(2026, 12, 28)
    )

    return {
        "suite": "tradesure_phase19_synthetic_benchmark",
        "standard_matching_accuracy": round(std_correct / len(standard_cases), 4),
        "standard_cases_passed": f"{std_correct}/{len(standard_cases)}",
        "grouped_matching_accuracy": round(grp_correct / len(grouped_cases), 4),
        "grouped_cases_passed": f"{grp_correct}/{len(grouped_cases)}",
        "false_reconciliation_count": false_reconciled,
        "false_reconciliation_rate": round(false_reconciled / (non_matched + 2), 4),
        "standard_suite_latency_ms": round(std_ms, 3),
        "bulk_500_pairs_latency_ms": round(bulk_ms, 3),
        "bulk_pairs_per_second": round(500 / (bulk_ms / 1000), 1) if bulk_ms > 0 else None,
        "calendar_arithmetic_verified": cal_ok,
        "note": "Measured locally on labeled synthetic in-memory trade records; OCR requires Tesseract runtime.",
    }


if __name__ == "__main__":
    print(json.dumps(run_benchmarks(), indent=2))
