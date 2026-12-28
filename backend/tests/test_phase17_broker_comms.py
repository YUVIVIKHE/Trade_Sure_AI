"""Phase 17 tests: Broker email automation (sandbox, dedup, correlation, maker-checker, SMTP/IMAP mocks)."""
import base64
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings
from test_phase10_stabilization import synthetic_batch


def test_outbound_maker_checker_allowlist_and_sandbox_delivery(sign_in, monkeypatch):
    ops, checker = sign_in("operations"), sign_in("approver")
    monkeypatch.setattr(get_settings(), "email_mode", "sandbox")
    monkeypatch.setattr(get_settings(), "email_allowed_domains", "broker.example")
    _, detail = synthetic_batch(ops)

    draft = ops.post("/broker-comms/outbound/draft", json={
        "case_id": detail["id"], "to_address": "confirm@evil.test",
    })
    assert draft.status_code == 201, draft.text
    mid = draft.json()["id"]

    # Non-allowlisted domain is rejected before approval.
    assert ops.post(f"/broker-comms/messages/{mid}/request-approval").status_code == 422

    # Fix recipient to allowlisted domain, submit for approval.
    assert ops.patch(f"/broker-comms/messages/{mid}", json={
        "to_address": "ops@broker.example", "subject": f"Trade {detail['trade_ref']}: check",
        "body": "Please send amended confirmation."}).status_code == 200
    # Cannot send unapproved draft!
    assert ops.post(f"/broker-comms/messages/{mid}/send", json={"confirm": True}).status_code == 409
    assert ops.post(f"/broker-comms/messages/{mid}/request-approval").status_code == 200

    # Maker-checker: requester cannot approve own message!
    assert ops.post(f"/broker-comms/messages/{mid}/approve",
                    json={"comment": "self approve"}).status_code == 403
    admin = sign_in("admin")
    assert admin.post(f"/broker-comms/messages/{mid}/approve",
                      json={"comment": "approved"}).status_code == 200

    # Sandbox send succeeds once; repeat returns 409 (no duplicate send!).
    sent = ops.post(f"/broker-comms/messages/{mid}/send", json={"confirm": True})
    assert sent.status_code == 200 and sent.json()["status"] == "SENT"
    assert sent.json()["channel"] == "SANDBOX"
    assert ops.post(f"/broker-comms/messages/{mid}/send", json={"confirm": True}).status_code == 409


def test_inbound_dedup_correlation_and_amendment_linking(sign_in):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    original_doc_id = detail["result"]["broker_snapshot"]["document_id"]
    orig_bytes = ops.get(f"/documents/{original_doc_id}/download").content

    amend_csv = (
        "Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,"
        "Currency,Trade Value,Counterparty,Amendment Reference\n"
        "P10,2026-12-23,2026-12-24,BUY,Synthetic,INE009A01021,200,1500,INR,300000,Fictional Broker,EML-1\n"
    ).encode()
    payload = {
        "from_address": "confirm@broker.example",
        "subject": "Re: Trade P10 amended confirmation",
        "body": "Attached corrected confirmation for P10.",
        "message_id": "<reply-p10-001@broker.example>",
        "attachments": [{"filename": "p10_amended.csv",
                         "content_base64": base64.b64encode(amend_csv).decode()}],
    }
    first = ops.post("/broker-comms/inbound/sandbox", json=payload)
    assert first.status_code == 201, first.text
    assert first.json()["duplicate"] is False
    assert first.json()["correlation_status"] == "EXACT_MATCH"
    assert first.json()["case_id"] == detail["id"]

    # Repeated message is deduplicated cleanly with zero duplicate effects!
    dup = ops.post("/broker-comms/inbound/sandbox", json=payload)
    assert dup.status_code == 201 and dup.json()["duplicate"] is True
    assert dup.json()["id"] == first.json()["id"]

    # Process amendment attachment -> links amendment without auto-approving!
    proc = ops.post(f"/broker-comms/messages/{first.json()['id']}/process-amendment")
    assert proc.status_code == 200, proc.text
    assert proc.json()["outcomes"][0]["status"] == "LINKED"
    amendment_id = proc.json()["outcomes"][0]["amendment_id"]
    # Original document bytes remain untouched!
    assert ops.get(f"/documents/{original_doc_id}/download").content == orig_bytes
    # Case is NOT auto-resolved until independent checker approves + reverifies!
    assert ops.get(f"/exceptions/{detail['id']}").json()["status"] != "RESOLVED"

    # Re-running process-amendment is idempotent.
    proc2 = ops.post(f"/broker-comms/messages/{first.json()['id']}/process-amendment")
    assert proc2.json()["outcomes"][0]["status"] == "ALREADY_LINKED"

    # Independent approval + reverification resolves trade.
    req = ops.post("/approvals", json={
        "case_id": detail["id"], "kind": "AMEND_CONFIRMATION",
        "reason": "Broker email amendment", "payload": {"amendment_id": amendment_id}}).json()
    assert checker.post(f"/approvals/{req['id']}/approve", json={"comment": "verified"}).status_code == 200
    assert ops.post(f"/exceptions/{detail['id']}/reverify").status_code == 200
    assert ops.get(f"/exceptions/{detail['id']}").json()["status"] == "RESOLVED"


def test_inbound_eml_upload_and_smtp_retry_and_imap_mock(sign_in, monkeypatch):
    ops, admin = sign_in("operations"), sign_in("admin")
    _, detail = synthetic_batch(ops)

    # EML ingestion test
    msg = EmailMessage()
    msg["From"] = "desk@broker.example"
    msg["To"] = "reconcile@bank.example"
    msg["Subject"] = "Unmatched general inquiry"
    msg["Message-ID"] = "<eml-unmatched-01@broker.example>"
    msg.set_content("Hello, checking on status.")
    uploaded = ops.post("/broker-comms/inbound/eml",
                        files={"file": ("msg.eml", msg.as_bytes(), "message/rfc822")})
    assert uploaded.status_code == 201 and uploaded.json()["correlation_status"] == "UNMATCHED"
    # Manual correlation works.
    corr = ops.post(f"/broker-comms/messages/{uploaded.json()['id']}/correlate",
                    json={"case_id": detail["id"], "note": "Linked by desk"})
    assert corr.status_code == 200 and corr.json()["correlation_status"] == "EXACT_MATCH"

    # SMTP failure records bounded RETRY_PENDING without leaking creds.
    monkeypatch.setattr(get_settings(), "email_mode", "smtp")
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.test")
    monkeypatch.setattr(get_settings(), "smtp_from", "ops@bank.example")
    monkeypatch.setattr(get_settings(), "email_allowed_domains", "")

    class FailingSMTP:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def send_message(self, m): raise OSError("network down")

    monkeypatch.setattr(smtplib, "SMTP", FailingSMTP)
    draft = ops.post("/broker-comms/outbound/draft", json={
        "case_id": detail["id"], "to_address": "ops@broker.example"}).json()
    ops.post(f"/broker-comms/messages/{draft['id']}/request-approval")
    admin.post(f"/broker-comms/messages/{draft['id']}/approve", json={"comment": "checked"})
    fail = ops.post(f"/broker-comms/messages/{draft['id']}/send", json={"confirm": True})
    assert fail.status_code == 502
    state = ops.get(f"/broker-comms/messages/{draft['id']}").json()
    assert state["status"] == "RETRY_PENDING" and state["attempts"] == 1

    # Unconfigured IMAP returns 503 cleanly.
    assert ops.post("/broker-comms/inbound/poll").status_code == 503
    # Configured IMAP polls with mock client.
    monkeypatch.setattr(get_settings(), "imap_host", "imap.test")
    monkeypatch.setattr(get_settings(), "imap_username", "user@test")
    monkeypatch.setattr(get_settings(), "imap_password", "secret")

    import imaplib
    class FakeIMAP:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, u, p): return ("OK", [b""])
        def select(self, f): return ("OK", [b"1"])
        def search(self, *a): return ("OK", [b"1"])
        def fetch(self, uid, spec): return ("OK", [(b"1 (RFC822)", msg.as_bytes())])
        def store(self, *a): return ("OK", [b""])

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP)
    polled = ops.post("/broker-comms/inbound/poll")
    assert polled.status_code == 200 and polled.json()["duplicates"] == 1
