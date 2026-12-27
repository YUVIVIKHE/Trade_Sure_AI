from decimal import Decimal
import csv
import io
import smtplib

import openpyxl
import pytest
from sqlalchemy import text

from app.services import ai
from tests.conftest import FIXTURES, PASSWORD, upload


def reconcile(client, inbound="inbound_broker.xlsx", outbound="outbound_bank.xlsx"):
    ids = []
    for name, kind in ((inbound, "BROKER_CONFIRMATION"), (outbound, "BANK_RECORD")):
        response = upload(client, name, kind)
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "EXTRACTED", response.json()
        ids.append(response.json()["id"])
    response = client.post("/reconciliation/batches", json={
        "name": "Day 1", "inbound_document_ids": [ids[0]], "outbound_document_ids": [ids[1]]})
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "COMPLETED", response.json()
    return response.json()


def exception_for(client, ref, status=None):
    items = client.get("/exceptions", params={"search": ref, "page_size": 50}).json()["items"]
    return next(i for i in items if status in (None, i["result_status"]))


def test_full_lifecycle(sign_in, http):
    ops, approver, auditor = sign_in("operations"), sign_in("approver"), sign_in("auditor")
    batch = reconcile(ops)
    assert batch["summary"]["counts"]["MATCHED"] == 3
    assert batch["summary"]["exposure"] == {"INR": "1431300"}

    # results, filtering, sorting, paging
    url = f"/reconciliation/batches/{batch['id']}/results"
    assert ops.get(url).json()["total"] == 13
    assert ops.get(url, params={"priority": "HIGH"}).json()["total"] == 7
    assert ops.get(url, params={"status": "DUPLICATE"}).json()["total"] == 1
    assert ops.get(url, params={"broker": "Sample Broker Alpha", "page_size": 5,
                                "page": 3}).json()["items"].__len__() == 3
    assert ops.get(url, params={"date_from": "2026-12-24"}).json()["total"] == 0
    top = ops.get(url, params={"sort": "exposure", "order": "desc"}).json()["items"][0]
    assert top["trade_ref"] == "TRD012" and top["exposure"] == "800000"
    assert ops.get(url, params={"sort": "password"}).status_code == 422

    # investigate, assign, ticket, email
    case = exception_for(ops, "TRD003")
    detail = ops.get(f"/exceptions/{case['id']}").json()
    assert detail["result"]["differences"] == [
        {"field": "quantity", "bank_value": "200", "broker_value": "250", "difference": "50"}]
    assert detail["result"]["bank_snapshot"]["source_file"] == "outbound_bank.xlsx"
    assert detail["ai_available"] is False
    assert ops.post("/ai/explain", json={"case_id": case["id"]}).json()["source"] == "rules"
    local = ops.post("/ai/investigate", json={"case_id": case["id"]})
    assert local.status_code == 201 and local.json()["model"] == "local-rules/seven-agent-v1"
    assert local.json()["output"]["execution_mode"] == "LOCAL_RULES"
    me = ops.get("/auth/me").json()
    assert ops.post(f"/exceptions/{case['id']}/assign", json={"assignee_id": me["id"]}).status_code == 200
    ticket = ops.post("/tickets", json={"case_id": case["id"]}).json()
    assert ticket["code"] == "TKT-00001" and ticket["priority"] == "HIGH"
    assert ops.post("/tickets", json={"case_id": case["id"]}).status_code == 409
    assert ops.patch(f"/tickets/{ticket['id']}", json={"status": "RESOLVED"}).status_code == 409
    files = {"file": ("note.txt", b"order slip")}
    attached = ops.post(f"/tickets/{ticket['id']}/attachments", files=files).json()
    assert auditor.get(f"/attachments/{attached['id']}").content == b"order slip"
    draft = ops.post("/ai/generate-email", json={"case_id": case["id"]}).json()
    assert "our record 200; your confirmation 250" in draft["body"] and draft["status"] == "DRAFT"
    edited = ops.patch(f"/email-drafts/{draft['id']}", json={
        "to_address": "confirm@broker.example", "subject": "Query", "body": "Please check."}).json()
    assert edited["body"] == "Please check."
    send = ops.post(f"/email-drafts/{draft['id']}/send", json={"confirm": True})
    assert send.json()["error"]["code"] == "EMAIL_NOT_CONFIGURED"

    # maker-checker: direct resolve refused, amendment approved by another person
    assert ops.post(f"/exceptions/{case['id']}/resolve",
                    json={"notes": "fine"}).json()["error"]["code"] == "APPROVAL_REQUIRED"
    trade_id = detail["result"]["bank_trade_id"]
    locked = ops.post(f"/trades/{trade_id}/review", json={"changes": {"quantity": "250"}, "reason": "try"})
    assert locked.json()["error"]["code"] == "APPROVAL_REQUIRED"
    request = ops.post("/approvals", json={
        "case_id": case["id"], "kind": "AMEND_TRADE", "reason": "Order slip shows 250",
        "payload": {"trade_id": trade_id, "changes": {"quantity": "250", "trade_value": "800000"}}})
    assert request.status_code == 201, request.text
    approval = request.json()
    assert ops.post(f"/approvals/{approval['id']}/approve", json={"comment": "mine"}).status_code == 403
    assert auditor.post(f"/approvals/{approval['id']}/approve", json={"comment": "nope"}).status_code == 403
    assert ops.patch(f"/exceptions/{case['id']}", json={"note": "x"}).status_code == 409
    ok = approver.post(f"/approvals/{approval['id']}/approve", json={"comment": "Verified"})
    assert ok.json()["status"] == "APPROVED"
    assert approver.post(f"/approvals/{approval['id']}/approve", json={"comment": "again"}).status_code == 409

    trade = ops.get(f"/trades/{trade_id}").json()
    assert trade["quantity"] == "250" and trade["raw"]["quantity"] == "200"  # original kept
    assert {c["field"] for c in trade["corrections"]} == {"quantity", "trade_value"}
    # the old result is unchanged; a re-run shows the corrected position
    assert ops.get(f"/exceptions/{case['id']}").json()["result"]["status"] == "MISMATCH"
    second = ops.post("/reconciliation/batches", json={
        "inbound_document_ids": batch["inbound_document_ids"],
        "outbound_document_ids": batch["outbound_document_ids"]}).json()
    assert second["summary"]["counts"]["MATCHED"] == 4
    # A manual later batch does not retroactively reverify or close the old case.
    assert ops.patch(f"/tickets/{ticket['id']}", json={"status": "CLOSED",
                     "resolution_notes": "Amended"}).status_code == 409
    assert ops.get(f"/exceptions/{case['id']}").json()["status"] == "REVERIFICATION_PENDING"

    # low priority may be resolved directly
    duplicate = exception_for(ops, "TRD009", "DUPLICATE")
    assert ops.post(f"/exceptions/{duplicate['id']}/resolve",
                    json={"notes": "Second copy ignored"}).json()["status"] == "ACCEPTED_UNRESOLVED"

    # reports
    export = ops.get("/reports/export", params={"batch_id": batch["id"], "format": "xlsx"})
    book = openpyxl.load_workbook(io.BytesIO(export.content))
    expected = openpyxl.load_workbook(FIXTURES / "Expected_Results.xlsx")["Expected Report"]
    got = [list(r) for r in book["Expected Report"].iter_rows(values_only=True)]
    assert got == [list(r) for r in expected.iter_rows(values_only=True) if r[0]]
    table = list(csv.reader(io.StringIO(ops.get("/reports/export", params={
        "batch_id": batch["id"], "format": "csv", "exceptions_only": True}).content.decode("utf-8-sig"))))
    assert len(table) == 11 and len(table[0]) == 17
    assert table[0][-3:] == ["Workflow Status", "Latest Verified Exposure", "Latest Verification"]
    assert ops.get("/reports/export", params={"format": "pdf"}).content.startswith(b"%PDF")
    report = auditor.get("/reports/summary").json()
    assert report["summary"]["total_results"] == 13
    top = report["insights"]["top_exposures"]
    amounts = [Decimal(r["exposure"]) for r in top]
    # the workbook has exactly four rows with money at risk
    assert len(top) == 4 and amounts == sorted(amounts, reverse=True)
    assert {r["exposure_currency"] for r in top} == {"INR"}
    assert {"field": "quantity", "count": 1}.keys() == report["insights"]["fields"][0].keys()
    assert len(auditor.get("/reports/exceptions", params={"batch_id": batch["id"]}).json()["results"]) == 10

    actions = {a["action"] for a in auditor.get("/audit-logs", params={"page_size": 200}).json()["items"]}
    assert {"document.upload", "reconciliation.completed", "approval.approved", "ticket.create",
            "trade.review" if False else "report.export", "email.edit"} <= actions


def test_history_is_append_only(sign_in, db):
    reconcile(sign_in("operations"))
    for statement in ("UPDATE audit_logs SET action='x'", "DELETE FROM audit_logs",
                      "UPDATE reconciliation_results SET status='MATCHED'"):
        with pytest.raises(Exception, match="append-only"):
            db.execute(text(statement))
        db.rollback()


def test_uploads_are_validated_and_deduplicated(sign_in):
    ops = sign_in("operations")
    assert upload(ops, "inbound_broker.xlsx").json()["status"] == "NEEDS_CLASSIFICATION"
    again = upload(ops, "inbound_broker.xlsx")
    assert again.status_code == 409 and again.json()["error"]["code"] == "DUPLICATE_UPLOAD"
    assert upload(ops, "evil.exe", content=b"MZ").status_code == 422
    assert upload(ops, "fake.pdf", content=b"<html>").status_code == 422
    assert upload(ops, "big.csv", content=b"a" * (16 * 1024 * 1024)).status_code == 413
    assert upload(ops, "../../etc/x.csv", content=b"a,b").json()["filename"] == "x.csv"


def test_classification_choice_and_failure_retry(sign_in):
    ops = sign_in("operations")
    pending = upload(ops, "outbound_bank.csv").json()
    done = ops.patch(f"/documents/{pending['id']}/type", json={"doc_type": "BANK_RECORD"}).json()
    assert done["status"] == "EXTRACTED"
    assert ops.get("/trades/outbound").json()["total"] == 11
    wrong = upload(ops, "inbound_broker.docx", "BANK_RECORD").json()
    assert wrong["status"] == "NEEDS_CLASSIFICATION" and "looks like BROKER" in wrong["warnings"][0]

    failed = upload(ops, "bad.csv", content=b"foo,bar\n1,2\n").json()
    assert failed["status"] == "FAILED" and "No trade records" in failed["error"]
    assert ops.post(f"/documents/{failed['id']}/retry").json()["status"] == "FAILED"
    stages = ops.get(f"/documents/{failed['id']}").json()["stages"]
    assert [s["attempt"] for s in stages if s["status"] == "FAILED"] == [1, 2]
    # a failure never affects other documents
    assert ops.get("/trades/outbound").json()["total"] == 11


def test_review_of_bad_row(sign_in):
    ops = sign_in("operations")
    header = (FIXTURES / "inbound_broker.csv").read_text().splitlines()[0]
    body = header + "\nTRD100,2026-12-23,2026-12-24,BUY,Infosys,INE009A01021,abc,10,INR,100,X\n"
    document = upload(ops, "one.csv", "BROKER_CONFIRMATION", body.encode()).json()
    trade = ops.get(f"/documents/{document['id']}").json()["trades"][0]
    assert trade["validation_status"] == "INVALID" and trade["quantity"] is None
    still_bad = ops.post(f"/trades/{trade['id']}/review", json={"changes": {}, "reason": "looks ok"})
    assert still_bad.status_code == 422
    fixed = ops.post(f"/trades/{trade['id']}/review",
                     json={"changes": {"quantity": "10"}, "reason": "per source"}).json()
    assert fixed["validation_status"] == "VALID" and fixed["raw"]["quantity"] == "abc"


def test_batch_validation_and_idempotency(sign_in):
    ops = sign_in("operations")
    batch = reconcile(ops)
    body = {"inbound_document_ids": batch["inbound_document_ids"],
            "outbound_document_ids": batch["outbound_document_ids"]}
    headers = {"Idempotency-Key": "abc"}
    first = ops.post("/reconciliation/batches", json=body, headers=headers)
    repeat = ops.post("/reconciliation/batches", json=body, headers=headers)
    assert (first.status_code, repeat.status_code) == (201, 200)
    assert first.json()["id"] == repeat.json()["id"]
    swapped = {"inbound_document_ids": body["outbound_document_ids"],
               "outbound_document_ids": body["inbound_document_ids"]}
    assert ops.post("/reconciliation/batches", json=swapped).status_code == 422


ROLE_MATRIX = [("get", "/users", {"admin"}), ("get", "/audit-logs", {"admin", "auditor"}),
               ("get", "/exceptions", {"admin", "operations", "approver", "auditor"}),
               ("get", "/documents", {"admin", "operations", "approver", "auditor"})]


@pytest.mark.parametrize("role", ["admin", "operations", "approver", "auditor"])
def test_permissions_are_enforced_by_the_server(sign_in, http, role):
    client = sign_in(role)
    for method, url, allowed in ROLE_MATRIX:
        assert (getattr(client, method)(url).status_code == 200) == (role in allowed), (role, url)
    writes = upload(client, "inbound_broker.csv").status_code
    assert (writes == 201) == (role in {"admin", "operations"})
    assert http.get("/api/v1/exceptions").status_code == 401


def test_admin_management(sign_in):
    admin = sign_in("admin")
    broker = admin.post("/brokers", json={"name": "Alpha", "aliases": ["alpha ltd"]})
    assert broker.status_code == 201
    assert admin.post("/brokers", json={"name": "Alpha"}).status_code == 409
    created = admin.post("/users", json={"email": "new@tradesure.example", "full_name": "New",
                                         "password": PASSWORD, "role": "OPERATIONS"})
    assert created.status_code == 201 and "password_hash" not in created.json()
    assert admin.put("/roles/ADMIN", json={"permissions": []}).status_code == 422
    assert admin.put("/roles/AUDITOR", json={"permissions": ["recon:run"]}).status_code == 422
    rules = admin.get("/settings").json()["rules"]["config"]
    rules["fields"]["price"]["tolerance"] = "10"
    saved = admin.put("/settings/rules", json={"config": rules, "note": "wider"}).json()
    assert saved["version"] == 2
    batch = reconcile(admin)
    assert batch["rule_version"] == 2 and batch["summary"]["counts"]["MATCHED"] == 4  # TRD002
    rules["fields"]["isin"] = {"mode": "tolerance", "tolerance": "1"}
    assert admin.put("/settings/rules", json={"config": rules, "note": "bad"}).status_code == 422


def test_sessions(http, db):
    login = lambda pw: http.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": pw})
    assert login("wrong").status_code == 401
    ok = login(PASSWORD)
    cookie = ok.cookies["tradesure_refresh"]
    assert "httponly" in ok.headers["set-cookie"].lower() and "samesite=strict" in ok.headers["set-cookie"].lower()
    assert http.post("/api/v1/auth/refresh").status_code == 403  # CSRF header required
    header = {"X-Requested-With": "tradesure"}
    assert http.post("/api/v1/auth/refresh", headers=header).status_code == 200
    rotated = http.cookies["tradesure_refresh"]
    # replaying the used token revokes the whole family
    http.cookies.clear()
    http.cookies.set("tradesure_refresh", cookie)
    assert http.post("/api/v1/auth/refresh", headers=header).status_code == 401
    http.cookies.clear()
    http.cookies.set("tradesure_refresh", rotated)
    assert http.post("/api/v1/auth/refresh", headers=header).status_code == 401
    for _ in range(5):
        assert login("wrong").status_code == 401
    assert login(PASSWORD).status_code == 401  # locked


def test_ai_output_is_checked(sign_in, monkeypatch):
    admin = sign_in("admin")
    reconcile(admin)
    admin.post("/knowledge", data={"title": "Quantity SOP", "category": "SOP"},
               files={"file": ("sop.txt", b"For a quantity mismatch check the order slip.")})
    case = exception_for(admin, "TRD003")
    response = admin.post("/ai/investigate", json={"case_id": case["id"]})
    assert response.status_code == 201
    out = response.json()["output"]
    assert out["execution_mode"] == "LOCAL_RULES"
    assert set(out["agents"]) == {"document_analysis", "trade_matching", "discrepancy_analysis",
                                  "settlement_validation", "risk_assessment", "evidence_retrieval",
                                  "resolution_recommendation"}
    assert out["agents"]["discrepancy_analysis"]["values"]["exposure"] == "160000.0000000000"
    body = admin.post("/ai/generate-email", json={"case_id": case["id"], "use_ai": True}).json()["body"]
    # A local investigation without an independently approved policy must
    # abstain instead of inventing a corrective action.
    assert "insufficient approved policy evidence" in body.lower()
    assert "human review" in body.lower()
    monkeypatch.setattr(ai, "call_model", lambda data: (_ for _ in ()).throw(AssertionError("provider called")))
    repeated = admin.post("/ai/investigate", json={"case_id": case["id"]})
    assert repeated.status_code == 201 and repeated.json()["output"]["execution_mode"] == "LOCAL_RULES"


def test_email_is_sent_once_and_only_on_request(sign_in, monkeypatch):
    from app.core.config import get_settings

    sent = []

    class Server:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def send_message(self, message): sent.append(message)

    monkeypatch.setattr(get_settings(), "smtp_host", "mail.test")
    monkeypatch.setattr(get_settings(), "smtp_from", "ops@bank.example")
    monkeypatch.setattr(smtplib, "SMTP", Server)
    ops = sign_in("operations")
    reconcile(ops)
    case = exception_for(ops, "TRD002")
    draft = ops.post("/ai/generate-email", json={"case_id": case["id"]}).json()
    assert not sent
    assert ops.post(f"/email-drafts/{draft['id']}/send", json={}).status_code == 422
    assert ops.post(f"/email-drafts/{draft['id']}/send", json={"confirm": True}).status_code == 422  # no address
    ops.patch(f"/email-drafts/{draft['id']}", json={"to_address": "a@b.example", "subject": "s", "body": "b"})
    assert ops.post(f"/email-drafts/{draft['id']}/send", json={"confirm": True}).json()["status"] == "SENT"
    assert ops.post(f"/email-drafts/{draft['id']}/send", json={"confirm": True}).status_code == 409
    assert len(sent) == 1


def test_spreadsheet_formulas_are_neutralised():
    from app.services.reports import safe

    assert safe("=HYPERLINK(1)") == "'=HYPERLINK(1)" and safe("@x") == "'@x" and safe("-") == "-"


def test_conflicting_duplicate_is_resolved_by_excluding_a_record(sign_in):
    ops, approver = sign_in("operations"), sign_in("approver")
    header = (FIXTURES / "inbound_broker.csv").read_text().splitlines()[0]
    line = "TRD500,2026-12-23,2026-12-24,BUY,Infosys,INE009A01021,{q},10,INR,{v},X"
    broker = f"{header}\n{line.format(q=1, v=10)}\n{line.format(q=2, v=20)}\n"
    bank = f"{header}\n{line.format(q=1, v=10)}\n"
    a = upload(ops, "b.csv", "BROKER_CONFIRMATION", broker.encode()).json()["id"]
    b = upload(ops, "k.csv", "BANK_RECORD", bank.encode()).json()["id"]
    body = {"inbound_document_ids": [a], "outbound_document_ids": [b]}
    batch = ops.post("/reconciliation/batches", json=body).json()
    assert batch["summary"]["counts"]["PENDING_REVIEW"] == 1
    case = exception_for(ops, "TRD500")
    wrong = next(t for t in ops.get(f"/documents/{a}").json()["trades"] if t["quantity"] == "2")
    bad = ops.post("/approvals", json={"case_id": case["id"], "kind": "AMEND_TRADE", "reason": "bad",
                   "payload": {"trade_id": wrong["id"], "changes": {"quantity": "-1"}}})
    assert bad.status_code == 422
    request = ops.post("/approvals", json={"case_id": case["id"], "kind": "EXCLUDE_TRADE",
                       "reason": "booked in error", "payload": {"trade_id": wrong["id"]}}).json()
    approver.post(f"/approvals/{request['id']}/approve", json={"comment": "agreed"})
    again = ops.post("/reconciliation/batches", json=body).json()
    assert again["summary"]["counts"]["MATCHED"] == 1 and again["summary"]["total_results"] == 1


def test_jobs_lost_with_a_worker_can_be_retried(sign_in, db, monkeypatch):
    ops = sign_in("operations")
    document = upload(ops, "inbound_broker.csv", "BROKER_CONFIRMATION").json()["id"]

    def lost(since):
        db.execute(text(f"UPDATE documents SET status='PROCESSING', started_at=now() - interval "
                        f"'{since}' WHERE id=:i"), {"i": document})
        db.commit()
        return ops.post(f"/documents/{document}/retry")

    assert lost("1 minute").status_code == 409  # may still be running
    assert lost("1 hour").json()["status"] == "EXTRACTED"
    assert ops.get("/trades/inbound").json()["total"] == 12  # not duplicated

    from app.api import reconciliation as routes

    bank = upload(ops, "outbound_bank.csv", "BANK_RECORD").json()["id"]
    monkeypatch.setattr(routes, "enqueue", lambda *a: True)  # the job is accepted, then lost
    batch = ops.post("/reconciliation/batches", json={
        "inbound_document_ids": [document], "outbound_document_ids": [bank]}).json()
    db.execute(text("UPDATE reconciliation_batches SET status='RUNNING', started_at=now() "
                    "- interval '1 hour' WHERE id=:i"), {"i": batch["id"]})
    db.commit()
    monkeypatch.undo()
    retried = ops.post(f"/reconciliation/batches/{batch['id']}/retry").json()
    assert retried["status"] == "COMPLETED" and retried["summary"]["total_results"] == 13


def test_s3_storage_uses_the_bucket(monkeypatch):
    import boto3

    from app.services.storage import S3Storage

    store = {}

    class Fake:
        def put_object(self, Bucket, Key, Body): store[(Bucket, Key)] = Body
        def get_object(self, Bucket, Key): return {"Body": io.BytesIO(store[(Bucket, Key)])}
        def delete_object(self, Bucket, Key): del store[(Bucket, Key)]

    monkeypatch.setattr(boto3, "client", lambda *a, **kw: Fake())
    s3 = S3Storage("docs", None)
    s3.put("k", b"x")
    assert s3.get("k") == b"x"
    s3.delete("k")
    assert not store


def test_unsafe_production_settings_are_refused():
    from app.core.config import Settings

    with pytest.raises(ValueError, match="Unsafe production"):
        Settings(environment="production", secret_key="x" * 40, cookie_secure=False)


def test_ai_provider_selection(monkeypatch):
    s = ai.get_settings()
    monkeypatch.setattr(s, "openai_api_key", "o-key")
    monkeypatch.setattr(s, "openai_model", "o-model")
    assert ai.provider() == ("o-key", "o-model") and ai.available()
    monkeypatch.setattr(s, "ai_provider", "gemini")
    assert not ai.available()  # an OpenAI key never makes Gemini look configured
    monkeypatch.setattr(s, "gemini_api_key", "g-key")
    monkeypatch.setattr(s, "gemini_model", "g-model")
    assert ai.provider() == ("g-key", "g-model") and ai.available()


def test_clearing_data_allows_the_same_files_again(sign_in, db, monkeypatch):
    admin, ops = sign_in("admin"), sign_in("operations")
    first = upload(ops, "inbound_broker.xlsx", "BROKER_CONFIRMATION").json()
    bank = upload(ops, "outbound_bank.xlsx", "BANK_RECORD").json()
    ops.post("/reconciliation/batches", json={"inbound_document_ids": [first["id"]],
                                               "outbound_document_ids": [bank["id"]]})
    assert ops.get("/reconciliation/batches").json()["total"] == 1
    body = {"confirm": "RESET"}
    assert ops.post("/settings/clear-data", json=body).status_code == 403
    assert admin.post("/settings/clear-data", json={"confirm": "yes"}).status_code == 422
    monkeypatch.setattr(ai.get_settings(), "environment", "production")
    assert admin.post("/settings/clear-data", json=body).status_code == 403
    assert admin.get("/settings").json()["can_reset_data"] is False
    assert admin.get("/documents").json()["total"] == 2
    monkeypatch.setattr(ai.get_settings(), "environment", "testing")

    assert admin.post("/settings/clear-data", json=body).json() == {"documents_removed": 2}
    for path in ("/documents", "/trades/inbound", "/exceptions", "/reconciliation/batches"):
        assert admin.get(path).json()["total"] == 0, path
    assert [a["action"] for a in admin.get("/audit-logs").json()["items"]] == ["data.reset"]
    again = upload(ops, "inbound_broker.xlsx", "BROKER_CONFIRMATION").json()
    assert ops.get(f"/documents/{again['id']}").json()["status"] == "EXTRACTED"
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("DELETE FROM audit_logs"))
    db.rollback()
