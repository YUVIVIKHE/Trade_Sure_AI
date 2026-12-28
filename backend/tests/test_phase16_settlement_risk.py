"""Phase 16 tests: Versioned SSI, market calendars, settlement readiness, and explainable risk."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from test_phase10_stabilization import synthetic_batch


def _matched_batch(ops, *, settle_date="2026-12-24", extra_col="", extra_val="",
                   trade_ref="S16M1", counterparty="Fictional Broker", currency="INR"):
    header = (f"Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,"
              f"Currency,Trade Value,Counterparty,Source{extra_col}\n")
    ids = []
    for kind in ("BROKER_CONFIRMATION", "BANK_RECORD"):
        body = (header + f"{trade_ref},2026-12-23,{settle_date},BUY,Synthetic,"
                f"INE009A01021,100,1500,{currency},150000,{counterparty},{kind}{extra_val}\n")
        res = ops.post("/documents/upload",
                       files={"file": (f"{trade_ref}-{kind}.csv", body.encode())},
                       data={"doc_type": kind})
        assert res.status_code == 201, res.text
        ids.append(res.json()["id"])
    batch = ops.post("/reconciliation/batches", json={
        "name": f"Settlement {trade_ref}",
        "inbound_document_ids": ids[:1], "outbound_document_ids": ids[1:]})
    assert batch.status_code == 201, batch.text
    result = ops.get(f"/reconciliation/batches/{batch.json()['id']}/results").json()["items"][0]
    return batch.json(), result


def test_zero_diff_with_missing_expired_conflicting_or_wrong_ssi_blocks_readiness(sign_in):
    admin, approver, ops = sign_in("admin"), sign_in("approver"), sign_in("operations")
    _, result = _matched_batch(ops, trade_ref="S16-ZERO", extra_col=",Account Number", extra_val=",WRONG-ACCT-999")
    assert result["status"] == "MATCHED"
    assert Decimal(result["exposure"]) == Decimal("0")

    # 1. Missing approved SSI blocks readiness even when gross discrepancy is 0.
    missing = ops.get(f"/settlement/results/{result['id']}").json()["latest"]
    assert missing["readiness_status"] == "BLOCKED"
    assert missing["actual_settlement_status"] == "NOT_SETTLED"
    assert any("No approved standing settlement instruction" in r for r in missing["blocking_reasons"])

    # Cannot mark actual settlement SETTLED while readiness is BLOCKED.
    bad_settle = ops.post(f"/settlement/results/{result['id']}/assess",
                          json={"actual_settlement_status": "SETTLED"})
    assert bad_settle.status_code == 409

    # 2. Expired SSI blocks readiness.
    exp_ssi = admin.post("/settlement/instructions", json={
        "counterparty": "Fictional Broker", "currency": "INR", "market": "DEFAULT",
        "account_number": "ACCT-OK-001", "beneficiary_name": "Bank Custody",
        "effective_from": "2025-01-01", "effective_to": "2025-12-31",
    })
    assert exp_ssi.status_code == 201, exp_ssi.text
    # Maker-checker: creator cannot approve own SSI.
    assert admin.post(f"/settlement/instructions/{exp_ssi.json()['id']}/approve",
                      json={"comment": "self"}).status_code == 403
    assert approver.post(f"/settlement/instructions/{exp_ssi.json()['id']}/approve",
                         json={"comment": "checked"}).status_code == 200
    expired_check = ops.post(f"/settlement/results/{result['id']}/assess").json()
    assert expired_check["readiness_status"] == "BLOCKED"
    assert any(c["code"] == "EXPIRED_SSI" for c in expired_check["checks"])

    # 3. Active SSI mismatch on account number blocks readiness even at 0 financial diff!
    active_1 = admin.post("/settlement/instructions", json={
        "counterparty": "Fictional Broker", "currency": "INR", "market": "DEFAULT",
        "account_number": "ACCT-OK-001", "beneficiary_name": "Bank Custody",
        "effective_from": "2026-01-01",
    }).json()
    assert approver.post(f"/settlement/instructions/{active_1['id']}/approve",
                         json={"comment": "approved"}).status_code == 200
    mismatch_check = ops.post(f"/settlement/results/{result['id']}/assess").json()
    assert mismatch_check["readiness_status"] == "BLOCKED"
    assert any(c["code"] == "SSI_ACCOUNT_NUMBER_MISMATCH" for c in mismatch_check["checks"])

    # Matching override confirms readiness -> READY (yet actual_settlement remains NOT_SETTLED!).
    ready_check = ops.post(f"/settlement/results/{result['id']}/assess",
                           json={"broker_ssi": {"account_number": "ACCT-OK-001"}}).json()
    assert ready_check["readiness_status"] == "READY"
    assert ready_check["actual_settlement_status"] == "NOT_SETTLED"

    # 4. Two conflicting active approved SSIs block readiness.
    active_2 = admin.post("/settlement/instructions", json={
        "counterparty": "Fictional Broker", "currency": "INR", "market": "DEFAULT",
        "account_number": "ACCT-CONFLICT-002", "beneficiary_name": "Other Custody",
        "effective_from": "2026-06-01",
    }).json()
    assert approver.post(f"/settlement/instructions/{active_2['id']}/approve",
                         json={"comment": "second"}).status_code == 200
    conflict_check = ops.post(f"/settlement/results/{result['id']}/assess",
                              json={"broker_ssi": {"account_number": "ACCT-OK-001"}}).json()
    assert conflict_check["readiness_status"] == "BLOCKED"
    assert any(c["code"] == "CONFLICTING_SSI" for c in conflict_check["checks"])


def test_calendar_holiday_blocks_settlement_and_reverification(sign_in):
    admin, approver, ops = sign_in("admin"), sign_in("approver"), sign_in("operations")
    cal = admin.post("/settlement/calendars", json={
        "market": "DEFAULT", "currency": "INR", "name": "NSE Synthetic Calendar",
        "settlement_cycle_days": 1, "weekend_days": [5, 6],
        "holidays": ["2026-12-24"],
    })
    assert cal.status_code == 201, cal.text
    assert admin.post(f"/settlement/calendars/{cal.json()['id']}/approve",
                      json={"comment": "self"}).status_code == 403
    assert approver.post(f"/settlement/calendars/{cal.json()['id']}/approve",
                         json={"comment": "approved"}).status_code == 200

    # Create active SSI so holiday is the blocker.
    ssi = admin.post("/settlement/instructions", json={
        "counterparty": "Fictional Broker", "currency": "INR", "market": "DEFAULT",
        "account_number": "ACCT-100", "beneficiary_name": "Custody",
        "effective_from": "2026-01-01",
    }).json()
    assert approver.post(f"/settlement/instructions/{ssi['id']}/approve",
                         json={"comment": "checked"}).status_code == 200

    _, detail = synthetic_batch(ops)
    # Amend price to 1500 (zero financial discrepancy), then reverify -> holiday STILL blocks!
    req = ops.post("/approvals", json={
        "case_id": detail["id"], "kind": "AMEND_TRADE", "reason": "Price fixed",
        "payload": {"trade_id": detail["result"]["broker_trade_id"],
                    "changes": {"price": "1500", "trade_value": "300000"}}}).json()
    assert approver.post(f"/approvals/{req['id']}/approve", json={"comment": "checked"}).status_code == 200
    rev = ops.post(f"/exceptions/{detail['id']}/reverify")
    assert rev.status_code == 200
    case = ops.get(f"/exceptions/{detail['id']}").json()
    assert case["status"] == "REVERIFICATION_FAILED"
    assert Decimal(case["reverification"]["exposure"]) == Decimal("0")
    assert case["reverification"]["settlement_readiness"] == "BLOCKED"
    assert any("holiday" in b.lower() for b in case["reverification"]["blocking_conditions"])


def test_explainable_risk_scoring_history_and_passport_integration(sign_in):
    admin, ops, auditor = sign_in("admin"), sign_in("operations"), sign_in("auditor")
    batch, detail = synthetic_batch(ops)
    result_id = detail["result"]["id"]

    # Risk assessment returns explainable factor breakdown.
    ra = ops.get(f"/risk/results/{result_id}").json()["latest"]
    assert 0 <= ra["score"] <= 100
    assert ra["band"] in ("LOW", "MEDIUM", "HIGH", "CRITICAL")
    assert ra["settlement_blocked"] is True
    assert any(f["code"] == "SETTLEMENT_READINESS" and f["points"] > 0 for f in ra["factors"])

    # Update versioned risk config and re-assess -> creates version 2!
    cfg = admin.get("/risk/config").json()["config"]
    cfg["settlement_blocked_points"] = 30
    updated = admin.put("/risk/config", json={"config": cfg, "note": "Raise SSI blocker weight"})
    assert updated.status_code == 200 and updated.json()["version"] == 2
    ra2 = ops.post(f"/risk/results/{result_id}/assess").json()
    assert ra2["config_version"] == 2 and ra2["version"] >= 2
    assert ra2["score"] >= ra["score"]

    # Portfolio summaries and queue work.
    s_sum = auditor.get("/settlement/summary", params={"batch_id": batch["id"]}).json()
    assert s_sum["readiness"]["BLOCKED"] >= 1
    r_sum = auditor.get("/risk/summary", params={"batch_id": batch["id"]}).json()
    assert r_sum["settlement_blocked_count"] >= 1
    queue = auditor.get("/risk/cases", params={"batch_id": batch["id"]}).json()
    assert queue["total"] >= 1

    # Evidence Passport & Lifecycle stage 9 reflect settlement & risk intelligence!
    passport = auditor.get(f"/passports/{result_id}").json()
    assert passport["settlement_validation"]["readiness_status"] == "BLOCKED"
    assert passport["settlement_validation"]["actual_settlement_status"] == "NOT_SETTLED"
    assert passport["risk_assessment"]["score"] == ra2["score"]
    assert "historical_evidence" in passport
    assert passport["historical_evidence"]["supporting_evidence_only"] is True
    lc = ops.get(f"/workflow/results/{result_id}/lifecycle").json()
    assert len(lc["stages"]) == 15
    assert lc["stages"][8]["status"] == "BLOCKED"
