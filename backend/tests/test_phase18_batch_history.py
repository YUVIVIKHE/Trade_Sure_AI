"""Phase 18 tests: Grouped partial-fill matching, bulk import jobs, stale recovery & historical intelligence."""
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.engine import matching as m
from app.engine.rules import RuleConfig


def _rec(id_, ref, qty, price, **kw):
    base = dict(id=id_, trade_ref=ref, trade_date=date(2026, 12, 23),
                settlement_date=date(2026, 12, 24), side="BUY", stock="Synthetic",
                isin="INE009A01021", quantity=Decimal(str(qty)), price=Decimal(str(price)),
                currency="INR", counterparty="Fictional Broker")
    base.update(kw)
    return m.Record(**base)


def test_grouped_partial_fill_matching_requires_identity_agreement():
    rules = RuleConfig()
    # Exact partial fill sum: 40@100 + 60@100 == 100@100 -> MATCHED
    ok = m.reconcile_grouped(
        [_rec("b1", "G1", 40, 100), _rec("b2", "G1", 60, 100)],
        [_rec("k1", "G1", 100, 100)], rules)
    assert len(ok) == 1 and ok[0].status == m.MATCHED and ok[0].exposure == Decimal("0")

    # Partial fill shortfall: 40 vs 100 -> MISMATCH with exact exposure 6000
    short = m.reconcile_grouped(
        [_rec("b1", "G2", 40, 100)],
        [_rec("k1", "G2", 60, 100), _rec("k2", "G2", 40, 100)], rules)
    assert short[0].status == m.MISMATCH and short[0].exposure == Decimal("6000")

    # Conflicting ISIN across fills -> PENDING_REVIEW (never auto-matched!)
    amb = m.reconcile_grouped(
        [_rec("b1", "G3", 50, 100, isin="INE009A01021"),
         _rec("b2", "G3", 50, 100, isin="INE467B01029")],
        [_rec("k1", "G3", 100, 100)], rules)
    assert amb[0].status == m.PENDING_REVIEW

    # Identical copies still stay DUPLICATE (not silently merged!).
    dup = m.reconcile_grouped(
        [_rec("b1", "G4", 100, 100), _rec("b2", "G4", 100, 100)],
        [_rec("k1", "G4", 100, 100)], rules)
    assert any(r.status == m.DUPLICATE for r in dup)


def test_bulk_import_job_partial_failure_dedup_idempotency_and_stale_recovery(sign_in, db):
    ops = sign_in("operations")
    header = "Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,Currency,Trade Value,Counterparty\n"
    good_broker = (header + "B18,2026-12-23,2026-12-24,BUY,Alpha,INE009A01021,40,100,INR,4000,Broker One\n"
                   + "B18,2026-12-23,2026-12-24,BUY,Alpha,INE009A01021,60,100,INR,6000,Broker One\n").encode()
    good_bank = (header + "B18,2026-12-23,2026-12-24,BUY,Alpha,INE009A01021,100,100,INR,10000,Broker One\n").encode()
    bad_file = b"not,a,valid,trade,header\n1,2,3,4,5\n"

    files = [
        ("files", ("broker.csv", good_broker, "text/csv")),
        ("files", ("broker_dup.csv", good_broker, "text/csv")),
        ("files", ("bad.csv", bad_file, "text/csv")),
    ]
    res = ops.post("/batches/bulk-import", files=files,
                   data={"name": "Bulk Day 1", "doc_type": "BROKER_CONFIRMATION"},
                   headers={"Idempotency-Key": "bulk-key-1"})
    assert res.status_code == 201, res.text
    job = res.json()
    assert job["status"] == "PARTIAL_FAILED"
    assert job["succeeded_files"] == 1
    assert job["duplicate_files"] == 1
    assert job["failed_files"] == 1
    assert job["progress_pct"] == 100

    # Idempotent replay returns same job.
    again = ops.post("/batches/bulk-import", files=files,
                     data={"name": "Bulk Day 1", "doc_type": "BROKER_CONFIRMATION"},
                     headers={"Idempotency-Key": "bulk-key-1"})
    assert again.json()["id"] == job["id"]

    # Upload matching bank file and run GROUPED batch reconciliation!
    bank_doc = ops.post("/documents/upload", files={"file": ("bank.csv", good_bank)},
                        data={"doc_type": "BANK_RECORD"}).json()
    broker_doc_id = next(i["document_id"] for i in job["items"] if i["status"] == "IMPORTED")
    grouped = ops.post("/reconciliation/batches", json={
        "name": "Grouped test", "matching_mode": "GROUPED",
        "inbound_document_ids": [broker_doc_id],
        "outbound_document_ids": [bank_doc["id"]]})
    assert grouped.status_code == 201, grouped.text
    assert grouped.json()["summary"]["counts"]["MATCHED"] == 1

    # Stale job recovery resets stuck RUNNING job back to QUEUED safely.
    db.execute(text("UPDATE bulk_import_jobs SET status='RUNNING', started_at=now() - interval '2 hours' WHERE id=:i"),
               {"i": job["id"]})
    db.commit()
    rec = ops.post("/batches/jobs/recover-stale")
    assert rec.status_code == 200 and rec.json()["bulk_jobs"] == 1
    assert ops.get(f"/batches/jobs/{job['id']}").json()["status"] == "QUEUED"


def test_historical_intelligence_metrics_and_similar_resolutions(sign_in):
    ops, checker, auditor = sign_in("operations"), sign_in("approver"), sign_in("auditor")
    header = "Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,Currency,Trade Value,Counterparty\n"
    def upload_pair(ref, b_price, k_price):
        br = (header + f"{ref},2026-12-23,2026-12-24,BUY,Alpha,INE009A01021,100,{b_price},INR,{100*b_price},History Broker\n").encode()
        bk = (header + f"{ref},2026-12-23,2026-12-24,BUY,Alpha,INE009A01021,100,{k_price},INR,{100*k_price},History Broker\n").encode()
        b_id = ops.post("/documents/upload", files={"file": (f"{ref}_b.csv", br)}, data={"doc_type": "BROKER_CONFIRMATION"}).json()["id"]
        k_id = ops.post("/documents/upload", files={"file": (f"{ref}_k.csv", bk)}, data={"doc_type": "BANK_RECORD"}).json()["id"]
        batch = ops.post("/reconciliation/batches", json={"inbound_document_ids": [b_id], "outbound_document_ids": [k_id]}).json()
        return batch, ops.get("/exceptions", params={"batch_id": batch["id"]}).json()["items"][0]

    _, c1 = upload_pair("H1", 1505, 1500)
    _, c2 = upload_pair("H2", 1510, 1500)
    # Resolve c1 via maker-checker amendment + reverification.
    d1 = ops.get(f"/exceptions/{c1['id']}").json()
    req = ops.post("/approvals", json={
        "case_id": c1["id"], "kind": "AMEND_TRADE", "reason": "Historical price fix",
        "payload": {"trade_id": d1["result"]["broker_trade_id"],
                    "changes": {"price": "1500", "trade_value": "150000"}}}).json()
    assert checker.post(f"/approvals/{req['id']}/approve", json={"comment": "checked"}).status_code == 200
    assert ops.post(f"/exceptions/{c1['id']}/reverify").status_code == 200

    # Similar resolutions for c2 surfaces c1 as supporting evidence ONLY!
    sim = auditor.get(f"/intelligence/cases/{c2['id']}/similar-resolutions").json()
    assert sim["supporting_evidence_only"] is True
    assert sim["automatic_proof"] is False
    assert any(item["trade_ref"] == "H1" and item["supporting_evidence_only"] is True for item in sim["items"])

    # Broker metrics & summary reflect actual records.
    metrics = auditor.get("/intelligence/brokers").json()["items"]
    hb = next(x for x in metrics if x["broker"] == "History Broker")
    assert hb["total_trades"] == 2 and hb["exceptions"] == 2
    assert hb["exception_rate_pct"] == 100.0
    assert any(f["field"] == "price" for f in hb["recurring_fields"])
    summary = auditor.get("/intelligence/summary").json()
    assert summary["total_trades"] == 2
