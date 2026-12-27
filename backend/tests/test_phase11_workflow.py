"""Controlled approval, immutable evidence and deterministic reverification tests."""
from decimal import Decimal

import pytest

from test_phase10_stabilization import synthetic_batch


def amendment_csv(price: int, *, isin="INE009A01021", ref="P10") -> bytes:
    header = ("Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,"
              "Currency,Trade Value,Counterparty,Amendment Reference\n")
    return (header + f"{ref},2026-12-23,2026-12-24,BUY,Synthetic,{isin},200,{price},"
            f"INR,{200 * price},Fictional Broker,AMENDMENT-{price}-{isin}-{ref}\n").encode()


def submit_amendment(ops, approver, case_id, price, *, isin="INE009A01021", ref="P10"):
    uploaded = ops.post("/documents/upload", files={
        "file": (f"amendment-{price}-{isin}.csv", amendment_csv(price, isin=isin, ref=ref))},
        data={"doc_type": "BROKER_CONFIRMATION"})
    assert uploaded.status_code == 201, uploaded.text
    document = ops.get(f"/documents/{uploaded.json()['id']}").json()
    source = document["trades"][0]
    linked = ops.post(f"/exceptions/{case_id}/amendments", json={
        "document_id": document["id"], "source_trade_id": source["id"],
        "reason": "Fictional corrected broker confirmation"})
    return document, source, linked


def test_amendment_preserves_original_and_requires_checker_and_reverification(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    original_id = detail["result"]["broker_trade_id"]
    original_doc = detail["result"]["broker_snapshot"]["document_id"]
    old = ops.get(f"/documents/{original_doc}/download").content
    document, source, linked = submit_amendment(ops, checker, detail["id"], 1502)
    assert linked.status_code == 201, linked.text
    request = ops.post("/approvals", json={"case_id": detail["id"],
        "kind": "AMEND_CONFIRMATION", "reason": "Corrected confirmation received",
        "payload": {"amendment_id": linked.json()["id"]}})
    assert request.status_code == 201, request.text
    assert checker.post(f"/approvals/{request.json()['id']}/approve",
                        json={"comment": "Evidence reviewed"}).status_code == 200
    pending = ops.get(f"/exceptions/{detail['id']}").json()
    assert pending["status"] == "REVERIFICATION_PENDING"
    assert Decimal(ops.get(f"/trades/{original_id}").json()["price"]) == Decimal("1502")
    assert ops.get(f"/documents/{original_doc}/download").content == old
    assert source["document_id"] == document["id"]
    checked = ops.post(f"/exceptions/{detail['id']}/reverify")
    assert checked.status_code == 200
    case = ops.get(f"/exceptions/{detail['id']}").json()
    assert case["status"] == "REVERIFICATION_FAILED"
    assert Decimal(case["reverification"]["exposure"]) == Decimal("400")
    assert case["reverification"]["blocking_conditions"]
    reused = ops.post("/approvals", json={"case_id": detail["id"],
        "kind": "AMEND_CONFIRMATION", "reason": "Do not reuse consumed evidence",
        "payload": {"amendment_id": linked.json()["id"]}})
    assert reused.status_code == 409
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 200
    assert ops.get(f"/exceptions/{detail['id']}").json()["reverification"]["history"]


def test_full_amendment_reconciles_only_after_reverification(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    _, _, linked = submit_amendment(ops, checker, detail["id"], 1500)
    assert linked.status_code == 201
    request = ops.post("/approvals", json={"case_id": detail["id"],
        "kind": "AMEND_CONFIRMATION", "reason": "Corrected price confirmed",
        "payload": {"amendment_id": linked.json()["id"]}}).json()
    assert checker.post(f"/approvals/{request['id']}/approve",
                        json={"comment": "Reviewed source"}).status_code == 200
    case = ops.get(f"/exceptions/{detail['id']}").json()
    assert case["status"] == "REVERIFICATION_PENDING"
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 200
    case = ops.get(f"/exceptions/{detail['id']}").json()
    assert case["status"] == "RESOLVED"
    assert case["reverification"]["result_status"] == "MATCHED"
    assert Decimal(case["reverification"]["exposure"]) == Decimal("0")
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 409


@pytest.mark.parametrize("isin,ref", [("INE467B01029", "P10"), ("INE009A01021", "WRONG")])
def test_wrong_amendment_identity_is_rejected(sign_in, isin, ref):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    _, _, linked = submit_amendment(ops, checker, detail["id"], 1500, isin=isin, ref=ref)
    assert linked.status_code == 422
    case = ops.get(f"/exceptions/{detail['id']}").json()
    assert case["status"] != "RESOLVED"


def test_duplicate_amendment_link_and_unauthorized_reverification(sign_in):
    ops, checker, auditor = sign_in("operations"), sign_in("approver"), sign_in("auditor")
    _, detail = synthetic_batch(ops)
    doc, source, linked = submit_amendment(ops, checker, detail["id"], 1500)
    assert linked.status_code == 201
    duplicate = ops.post(f"/exceptions/{detail['id']}/amendments", json={
        "document_id": doc["id"], "source_trade_id": source["id"], "reason": "Duplicate"})
    assert duplicate.status_code == 409
    assert auditor.post(f"/exceptions/{detail['id']}/reverify").status_code == 403


def test_failed_reverification_can_recover_after_new_approved_correction(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    trade_id = detail["result"]["broker_trade_id"]
    req = ops.post("/approvals", json={"case_id": detail["id"], "kind": "AMEND_TRADE",
        "reason": "Partial correction", "payload": {"trade_id": trade_id,
        "changes": {"price": "1502", "trade_value": "300400"}}}).json()
    assert checker.post(f"/approvals/{req['id']}/approve", json={"comment": "Approved"}).status_code == 200
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 200
    assert ops.get(f"/exceptions/{detail['id']}").json()["status"] == "REVERIFICATION_FAILED"
    req = ops.post("/approvals", json={"case_id": detail["id"], "kind": "AMEND_TRADE",
        "reason": "Final correction", "payload": {"trade_id": trade_id,
        "changes": {"price": "1500", "trade_value": "300000"}}}).json()
    assert checker.post(f"/approvals/{req['id']}/approve", json={"comment": "Approved"}).status_code == 200
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 200
    assert ops.get(f"/exceptions/{detail['id']}").json()["status"] == "RESOLVED"


def test_accepted_exception_is_reported_as_unresolved(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    batch, detail = synthetic_batch(ops)
    request = ops.post("/approvals", json={"case_id": detail["id"],
        "kind": "ACCEPT_EXCEPTION", "reason": "Authorized risk acceptance",
        "payload": {}}).json()
    assert checker.post(f"/approvals/{request['id']}/approve",
                        json={"comment": "Risk accepted"}).status_code == 200
    case = ops.get(f"/exceptions/{detail['id']}").json()
    assert case["status"] == "ACCEPTED_UNRESOLVED"
    report = ops.get("/reports/exceptions", params={"batch_id": batch["id"]}).json()
    row = report["results"][0]
    assert row["workflow_status"] == "ACCEPTED_UNRESOLVED"
    assert Decimal(row["exposure"]) == Decimal("1000")
    summary = ops.get("/reports/summary", params={"batch_id": batch["id"]}).json()
    assert summary["workflow_counts"]["ACCEPTED_UNRESOLVED"] == 1


def test_excluded_trade_is_not_counted_as_reconciled(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    batch, detail = synthetic_batch(ops)
    request = ops.post("/approvals", json={"case_id": detail["id"],
        "kind": "EXCLUDE_TRADE", "reason": "Duplicate false booking", "payload": {
        "trade_id": detail["result"]["broker_trade_id"]}}).json()
    assert checker.post(f"/approvals/{request['id']}/approve",
                        json={"comment": "Source checked"}).status_code == 200
    report = ops.get("/reports/exceptions", params={"batch_id": batch["id"]}).json()
    assert report["results"][0]["workflow_status"] == "EXCLUDED"
    assert ops.get("/reports/summary", params={"batch_id": batch["id"]}).json()[
        "workflow_counts"]["EXCLUDED"] == 1


def test_approval_evidence_records_revisions_and_rule_version(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    trade_id = detail["result"]["broker_trade_id"]
    request = ops.post("/approvals", json={"case_id": detail["id"],
        "kind": "AMEND_TRADE", "reason": "Evidence snapshot", "payload": {
        "trade_id": trade_id, "changes": {"price": "1500"}}}).json()
    evidence = request["payload"]["_evidence"]
    assert evidence["trades"][trade_id]["revision"] == 1
    assert evidence["rule_version"] == 1
    assert checker.post(f"/approvals/{request['id']}/approve",
                        json={"comment": "Checked"}).status_code == 200


def test_pending_reverification_rejects_direct_workflow_bypass(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    trade_id = detail["result"]["broker_trade_id"]
    request = ops.post("/approvals", json={"case_id": detail["id"], "kind": "AMEND_TRADE",
        "reason": "Controlled correction", "payload": {"trade_id": trade_id,
        "changes": {"price": "1500", "trade_value": "300000"}}}).json()
    assert checker.post(f"/approvals/{request['id']}/approve",
                        json={"comment": "Checked"}).status_code == 200
    assert ops.patch(f"/exceptions/{detail['id']}", json={"status": "IN_PROGRESS"}).status_code == 409
    assert ops.post("/approvals", json={"case_id": detail["id"], "kind": "ACCEPT_EXCEPTION",
        "reason": "Must reverify first", "payload": {}}).status_code == 409
    assert ops.get(f"/exceptions/{detail['id']}").json()["status"] == "REVERIFICATION_PENDING"
