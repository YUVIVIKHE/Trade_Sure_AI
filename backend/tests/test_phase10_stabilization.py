"""Phase 10 regressions and explicit characterization of the deferred approval defect."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.engine import matching as m
from app.services.auth import check_password_policy


def record(identity, **changes):
    values = dict(trade_ref="P10", trade_date=date(2026, 12, 23),
                  settlement_date=date(2026, 12, 24), side="BUY", stock="Synthetic",
                  isin="INE009A01021", quantity=Decimal("200"), price=Decimal("1500"),
                  currency="INR", counterparty="Fictional Broker")
    values.update(changes)
    return m.Record(id=identity, **values)


@pytest.mark.parametrize("changes,status,fields", [
    ({}, m.MATCHED, set()),
    ({"price": Decimal("1505")}, m.MISMATCH, {"price"}),
    ({"quantity": Decimal("201")}, m.MISMATCH, {"quantity"}),
    ({"quantity": Decimal("201"), "price": Decimal("1505")}, m.MISMATCH, {"quantity", "price"}),
    ({"isin": "INE467B01029"}, m.MISMATCH, {"isin"}),
    ({"currency": "USD"}, m.MISMATCH, {"currency"}),
    ({"side": "SELL"}, m.MISMATCH, {"side"}),
    ({"counterparty": "Another Fictional Broker"}, m.MISMATCH, {"counterparty"}),
    ({"settlement_date": date(2026, 12, 25)}, m.MISMATCH, {"settlement_date"}),
    ({"status": "NEEDS_REVIEW"}, m.PENDING_REVIEW, set()),
    ({"status": "INVALID", "price": None}, m.PROCESSING_ERROR, set()),
])
def test_financial_scenarios(changes, status, fields):
    result = m.reconcile([record("broker", **changes)], [record("bank")])[0]
    assert result.status == status
    assert set(result.mismatched_fields) == fields


@pytest.mark.parametrize("scenario,status", [
    ("missing_bank", m.MISSING_IN_BANK), ("missing_broker", m.MISSING_FROM_BROKER),
    ("duplicate", m.DUPLICATE), ("ambiguous", m.PENDING_REVIEW),
])
def test_trade_identity_scenarios(scenario, status):
    inbound, outbound = [record("broker")], [record("bank")]
    if scenario == "missing_bank":
        outbound = []
    elif scenario == "missing_broker":
        inbound = []
    elif scenario == "duplicate":
        inbound.append(record("copy"))
    else:
        inbound.append(record("conflict", price=Decimal("1505")))
    assert m.reconcile(inbound, outbound)[-1].status == status


@pytest.mark.parametrize("price,expected", [("1505", "1000"), ("1502", "400"), ("1500", "0")])
def test_illustrative_exact_amounts(price, expected):
    bank, broker = record("bank"), record("broker", price=Decimal(price))
    rules = m.RuleConfig()
    assert m.computed_value(bank, rules) == Decimal("300000")
    assert m.computed_value(broker, rules) == Decimal("300000") + Decimal(expected)
    assert m.reconcile([broker], [bank])[0].exposure == Decimal(expected)


@pytest.mark.parametrize("password", ["!" * 12, "1234567890!!", "abcdefghijkl", "123456789012"])
def test_password_requires_letters_and_digits_or_symbols(password):
    with pytest.raises(AppError):
        check_password_policy(password)


@pytest.mark.parametrize("header,expected", [("invalid", 400), ("-1", 400), (str(18 * 1024 * 1024), 413)])
def test_malformed_request_size_has_safe_error(header, expected):
    from app.main import app

    with TestClient(app) as client:
        response = client.get("/health/live", headers={"Content-Length": header})
    assert response.status_code == expected
    assert response.headers["X-Correlation-ID"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_missing_ocr_dependency_is_reported_accurately(monkeypatch):
    from pathlib import Path

    import pytesseract

    from app.extraction.readers import ExtractionError, extract

    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "phase10-nonexistent-tesseract")
    data = (Path(__file__).parent / "fixtures" / "inbound_broker_scanned.pdf").read_bytes()
    with pytest.raises(ExtractionError, match="OCR engine .* is not installed"):
        extract("pdf", data)


def synthetic_batch(ops):
    header = "Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,Currency,Trade Value,Counterparty\n"
    ids = []
    for kind, price in (("BROKER_CONFIRMATION", 1505), ("BANK_RECORD", 1500)):
        body = header + f"P10,2026-12-23,2026-12-24,BUY,Synthetic,INE009A01021,200,{price},INR,{200 * price},Fictional Broker\n"
        response = ops.post("/documents/upload", files={"file": (kind + ".csv", body.encode())},
                            data={"doc_type": kind})
        assert response.status_code == 201, response.text
        ids.append(response.json()["id"])
    response = ops.post("/reconciliation/batches", json={"inbound_document_ids": ids[:1],
                                                        "outbound_document_ids": ids[1:]})
    assert response.status_code == 201, response.text
    batch = response.json()
    case = ops.get("/exceptions", params={"batch_id": batch["id"]}).json()["items"][0]
    detail = ops.get(f"/exceptions/{case['id']}").json()
    return batch, detail


@pytest.mark.parametrize("price,remaining,final_status", [
    ("1502", "400", "REVERIFICATION_FAILED"), ("1500", "0", "RESOLVED")])
def test_approval_requires_fresh_reverification(sign_in, price, remaining, final_status):
    ops, approver = sign_in("operations"), sign_in("approver")
    batch, detail = synthetic_batch(ops)
    approval = ops.post("/approvals", json={
        "case_id": detail["id"], "kind": "AMEND_TRADE", "reason": "Synthetic source checked",
        "payload": {"trade_id": detail["result"]["broker_trade_id"],
                    "changes": {"price": price, "trade_value": str(200 * int(price))}}})
    assert approval.status_code == 201, approval.text
    decision = approver.post(f"/approvals/{approval.json()['id']}/approve", json={"comment": "Checked source"})
    assert decision.status_code == 200, decision.text
    old = ops.get(f"/exceptions/{detail['id']}").json()
    assert old["status"] == "REVERIFICATION_PENDING"
    assert old["result"]["status"] == "MISMATCH" and Decimal(old["result"]["exposure"]) == 1000
    assert ops.get("/reconciliation/batches").json()["total"] == 1  # no automatic follow-up job
    checked = ops.post(f"/exceptions/{detail['id']}/reverify")
    assert checked.status_code == 200, checked.text
    old = ops.get(f"/exceptions/{detail['id']}").json()
    assert old["status"] == final_status
    assert Decimal(old["reverification"]["exposure"]) == Decimal(remaining)
    assert old["reverification"]["result_status"] == ("MISMATCH" if remaining != "0" else "MATCHED")
    repeat = ops.post("/reconciliation/batches", json={
        "inbound_document_ids": batch["inbound_document_ids"],
        "outbound_document_ids": batch["outbound_document_ids"]})
    assert repeat.status_code == 201, repeat.text
    results = ops.get(f"/reconciliation/batches/{repeat.json()['id']}/results").json()["items"]
    assert Decimal(results[0]["exposure"]) == Decimal(remaining)
    assert results[0]["status"] == ("MISMATCH" if remaining == "400" else "MATCHED")


def test_rejection_identity_and_self_approval(sign_in):
    maker, checker = sign_in("admin"), sign_in("approver")
    _, detail = synthetic_batch(maker)
    payload = {"case_id": detail["id"], "kind": "AMEND_TRADE", "reason": "Synthetic check",
               "payload": {"trade_id": "wrong-identity", "changes": {"price": "1500"}}}
    assert maker.post("/approvals", json=payload).status_code == 422
    payload["payload"]["trade_id"] = detail["result"]["broker_trade_id"]
    requested = maker.post("/approvals", json=payload)
    assert requested.status_code == 201
    assert maker.post("/approvals", json=payload).status_code == 409
    url = f"/approvals/{requested.json()['id']}"
    assert maker.post(url + "/approve", json={"comment": "My own request"}).status_code == 403
    assert checker.post(url + "/reject", json={"comment": "Correction rejected"}).status_code == 200
    assert checker.post(url + "/approve", json={"comment": "Already decided"}).status_code == 409
    assert maker.get(f"/exceptions/{detail['id']}").json()["status"] == "IN_PROGRESS"


def test_all_protected_api_operations_reject_anonymous_requests():
    from app.main import app

    checked = 0
    with TestClient(app) as client:
        for path, methods in app.openapi()["paths"].items():
            if not path.startswith("/api/v1/") or path in {
                "/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout",
            }:
                continue
            import re

            url = re.sub(r"\{[^}]+\}", "anonymous-probe", path)
            for method in methods:
                if method not in {"get", "post", "patch", "put", "delete"}:
                    continue
                response = client.request(method, url)
                assert response.status_code == 401, (method, path, response.status_code)
                checked += 1
    # This probes every protected operation published by the current OpenAPI
    # schema; additions should increase coverage without requiring a fixed count.
    assert checked >= 70


def test_concurrent_decisions_are_serialized(sign_in):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    ops, approver, admin = sign_in("operations"), sign_in("approver"), sign_in("admin")
    _, detail = synthetic_batch(ops)
    requested = ops.post("/approvals", json={"case_id": detail["id"], "kind": "ACCEPT_EXCEPTION",
                                             "reason": "Concurrent synthetic audit"}).json()
    barrier = Barrier(2)

    def decide(client):
        barrier.wait(timeout=10)
        return client.post(f"/approvals/{requested['id']}/approve", json={"comment": "Checked"}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(decide, [approver, admin]))
    assert sorted(responses) == [200, 409]
    history = ops.get(f"/exceptions/{detail['id']}").json()["events"]
    assert sum(e["kind"] == "APPROVED" for e in history) == 1


def test_stale_approval_cannot_overwrite_later_correction(sign_in):
    ops, approver = sign_in("operations"), sign_in("approver")
    batch, detail = synthetic_batch(ops)
    trade_id = detail["result"]["broker_trade_id"]

    def ask(case_id, price):
        response = ops.post("/approvals", json={
            "case_id": case_id, "kind": "AMEND_TRADE", "reason": "Synthetic version check",
            "payload": {"trade_id": trade_id, "changes": {"price": price, "trade_value": str(200 * int(price))}}})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    stale = ask(detail["id"], "1502")
    second = ops.post("/reconciliation/batches", json={
        "inbound_document_ids": batch["inbound_document_ids"],
        "outbound_document_ids": batch["outbound_document_ids"]}).json()
    case = ops.get("/exceptions", params={"batch_id": second["id"]}).json()["items"][0]
    fresh = ask(case["id"], "1500")
    assert approver.post(f"/approvals/{fresh}/approve", json={"comment": "Checked"}).status_code == 200
    response = approver.post(f"/approvals/{stale}/approve", json={"comment": "Checked"})
    assert response.status_code == 409
    assert ops.get(f"/approvals?status=STALE").json()["total"] == 1
    assert Decimal(ops.get(f"/trades/{trade_id}").json()["price"]) == Decimal("1500")
