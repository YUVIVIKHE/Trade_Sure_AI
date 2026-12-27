from decimal import Decimal

from sqlalchemy import select

from app.models import EvidencePassportSnapshot
from app.services.evidence_passport import checksum, export_bytes

from test_phase10_stabilization import synthetic_batch


def test_passport_projection_uses_saved_reconciliation_records_and_exact_decimal(sign_in):
    ops = sign_in("operations")
    _, detail = synthetic_batch(ops)
    passport = ops.get(f"/passports/{detail['result']['id']}")
    assert passport.status_code == 200, passport.text
    body = passport.json()
    assert body["identity"]["trade_id"] == detail["result"]["trade_ref"]
    assert Decimal(body["financial_evidence"]["internal"]["gross_trade_value"]) == Decimal("300000")
    assert Decimal(body["financial_evidence"]["broker"]["gross_trade_value"]) == Decimal("301000")
    assert Decimal(body["financial_evidence"]["initial_discrepancy"]) == Decimal("1000.00")
    assert body["projection_kind"] == "CURRENT_MUTABLE_PROJECTION"
    assert body["evidence_integrity"]["manifest_sha256"] == checksum(body["manifest"])
    assert body["evidence_integrity"]["status"] == "NOT_INDEPENDENTLY_VERIFIED"
    checked = ops.post(f"/passports/{detail['result']['id']}/integrity-check")
    assert checked.status_code == 200, checked.text
    assert checked.json()["status"] == "NOT_INDEPENDENTLY_VERIFIED"


def test_passport_export_formats_are_available_to_export_authorized_user(sign_in):
    admin = sign_in("admin")
    _, detail = synthetic_batch(admin)
    result_id = detail["result"]["id"]
    for format_name, media in (("json", "application/json"), ("csv", "text/csv"), ("pdf", "application/pdf")):
        response = admin.get(f"/passports/{result_id}/export", params={"format": format_name})
        assert response.status_code == 200, response.text
        assert media in response.headers["content-type"]
        assert response.content


def test_finalized_passport_snapshot_is_append_only_and_idempotent(sign_in, db):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    request = ops.post("/approvals", json={"case_id": detail["id"], "kind": "AMEND_TRADE",
        "reason": "Synthetic corrected trade", "payload": {"trade_id": detail["result"]["broker_trade_id"],
        "changes": {"price": "1500", "trade_value": "300000"}}})
    assert request.status_code == 201, request.text
    assert checker.post(f"/approvals/{request.json()['id']}/approve", json={"comment": "Verified"}).status_code == 200
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 200
    result_id = detail["result"]["id"]
    from app.models import Result
    matched = db.get(Result, result_id)
    assert matched is not None
    first = checker.post(f"/passports/{matched.id}/snapshots")
    assert first.status_code == 201, first.text
    saved = first.json()
    second = checker.post(f"/passports/{matched.id}/snapshots")
    assert second.status_code == 201, second.text
    assert second.json()["id"] == saved["id"]
    assert saved["integrity_verification"]["status"] == "VERIFIED"
    assert checker.get(f"/passports/{matched.id}/snapshots").json()["total"] == 1
    assert db.scalar(select(EvidencePassportSnapshot).where(EvidencePassportSnapshot.id == saved["id"])) is not None


def test_auditor_can_read_and_export_under_existing_permission_policy(sign_in):
    admin, auditor = sign_in("admin"), sign_in("auditor")
    batch, _ = synthetic_batch(admin)
    matched = admin.get(f"/reconciliation/batches/{batch['id']}/results").json()["items"][0]
    assert auditor.get(f"/passports/{matched['id']}").status_code == 200
    assert auditor.get(f"/passports/{matched['id']}/export", params={"format": "json"}).status_code == 200
    assert auditor.post(f"/passports/{matched['id']}/snapshots").status_code == 409


def test_passport_rejects_unauthenticated_requests(http):
    assert http.get("/api/v1/passports").status_code == 401


def test_export_csv_guards_formula_cells_and_json_uses_canonical_projection():
    passport = {"identity": {"trade_id": "=HYPERLINK(\"x\")", "security": "S", "isin": None,
                              "currency": "INR"}, "passport_id": "TP-1",
                "summary": {"reconciliation_status": "MATCHED", "workflow_status": None,
                            "final_outcome": "RECONCILED"},
                "financial_evidence": {"initial_discrepancy": "0.00", "remaining_discrepancy": None},
                "evidence_integrity": {"status": "VERIFIED", "manifest_sha256": "a" * 64}}
    csv_data, _, _ = export_bytes(passport, "csv")
    assert b"'=HYPERLINK" in csv_data
    json_data, _, _ = export_bytes(passport, "json")
    assert json_data.startswith(b"{") and b"\"passport_id\":\"TP-1\"" in json_data
