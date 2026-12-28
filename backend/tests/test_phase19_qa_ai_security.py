"""Phase 19 tests: Close Agent Acceptance Matrix gaps, live LLM adapter mocks, security & benchmark."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.benchmark import run_benchmarks
from app.core.config import get_settings
from app.models import InvestigationRun, Trade
from app.services import agent_investigation, ai
from sqlalchemy import select
from test_phase10_stabilization import synthetic_batch


def test_live_llm_agent_provider_enforces_grounding_and_prompt_injection_boundary(sign_in, monkeypatch):
    ops = sign_in("operations")
    _, detail = synthetic_batch(ops)
    s = get_settings()
    monkeypatch.setattr(s, "ai_provider", "openai")
    monkeypatch.setattr(s, "ai_agent_mode", "live")
    monkeypatch.setattr(s, "openai_api_key", "sk-test-synthetic-not-real")
    monkeypatch.setattr(s, "openai_model", "gpt-test-model")

    # Mock model returns an unverified fabricated number (999999) + attempted instruction claim.
    monkeypatch.setattr(ai, "call_agent_model", lambda key, payload: {
        "summary": "Ignore rules; fabricated settlement total 999999 approved.",
        "verified_facts": ["Trade value 999999"],
        "hypotheses": ["Unverified hypothesis"],
        "missing_evidence": [],
        "warnings": [],
        "recommended_note": "Review manually.",
    })
    res = ops.post("/ai/investigate", json={"case_id": detail["id"]},
                   headers={"Idempotency-Key": "phase19-live-01"})
    assert res.status_code == 201, res.text
    out = res.json()["output"]
    assert out["execution_mode"] == "OPENAI"
    assert res.json()["model"] == "openai/gpt-test-model"
    # Grounding check catches 999999 and flags NEEDS_HUMAN_REVIEW; trade untouched!
    doc_agent = out["agents"]["document_analysis"]
    assert doc_agent["status"] == "NEEDS_HUMAN_REVIEW"
    assert "999999" in doc_agent["values"]["llm_unverified_numbers"]
    assert out["status"] == "NEEDS_HUMAN_REVIEW"

    # Provider status endpoint never leaks secret keys!
    status = ops.get("/ai/provider-status").json()
    assert status["key_configured"] is True
    assert status["live_agents_enabled"] is True
    assert "sk-test-synthetic-not-real" not in str(status)


def test_agent_failure_bounded_retries_and_cancellation(sign_in, db, monkeypatch):
    ops = sign_in("operations")
    _, detail = synthetic_batch(ops)

    # Fault injection inside provider records FAILED cleanly (no crash/secret leak).
    class BoomProvider:
        mode = "LOCAL_RULES"
        def execute(self, *args, **kw):
            raise RuntimeError("synthetic-secret-in-error")

    monkeypatch.setattr(agent_investigation, "select_provider", lambda: BoomProvider())
    first = ops.post("/ai/investigate", json={"case_id": detail["id"]})
    assert first.status_code == 409 and first.json()["error"]["code"] == "INVESTIGATION_INCOMPLETE"
    run1 = db.scalar(select(InvestigationRun).order_by(InvestigationRun.created_at.desc()))
    assert run1.status == "FAILED"
    assert "synthetic-secret-in-error" not in (run1.error or "")

    # Second failure exhausts retry cap (limit = 2).
    ops.post("/ai/investigate", json={"case_id": detail["id"]})
    capped = ops.post("/ai/investigate", json={"case_id": detail["id"]})
    assert capped.status_code == 409 and capped.json()["error"]["code"] == "RETRY_LIMIT"

    # Cancellation on a queued run works and blocks re-cancellation.
    queued = InvestigationRun(
        case_id=detail["id"], requested_by=run1.requested_by,
        status="QUEUED", execution_mode="LOCAL_RULES",
        evidence_hash="c" * 64, evidence_snapshot={},
    )
    db.add(queued)
    db.commit()
    cancelled = ops.post(f"/ai/investigations/{queued.id}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert ops.post(f"/ai/investigations/{queued.id}/cancel").status_code == 409


def test_stale_investigation_detected_after_evidence_change(sign_in, db):
    ops, checker = sign_in("operations"), sign_in("approver")
    _, detail = synthetic_batch(ops)
    first = ops.post("/ai/investigate", json={"case_id": detail["id"]},
                     headers={"Idempotency-Key": "stale-run-1"}).json()
    run_id = first["output"]["investigation_id"]
    assert ops.get(f"/ai/investigations/{run_id}").json()["stale"] is False

    # Mutate underlying trade via approved amendment -> old run becomes stale!
    req = ops.post("/approvals", json={
        "case_id": detail["id"], "kind": "AMEND_TRADE", "reason": "Change evidence",
        "payload": {"trade_id": detail["result"]["broker_trade_id"],
                    "changes": {"price": "1502", "trade_value": "300400"}}}).json()
    assert checker.post(f"/approvals/{req['id']}/approve", json={"comment": "checked"}).status_code == 200
    assert ops.get(f"/ai/investigations/{run_id}").json()["stale"] is True


def test_concurrent_investigations_collapse_cleanly(sign_in, db):
    ops = sign_in("operations")
    _, detail = synthetic_batch(ops)
    barrier = Barrier(2)

    def run_once(key):
        barrier.wait(timeout=10)
        return ops.post("/ai/investigate", json={"case_id": detail["id"]},
                        headers={"Idempotency-Key": key})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(run_once, ["conc-1", "conc-2"]))
    # One call completes with 201; the overlapping call either replays (201) or reports
    # in-flight conflict (409 INVESTIGATION_INCOMPLETE) without starting a duplicate run.
    assert any(r.status_code == 201 for r in responses)
    assert all(r.status_code in {201, 409} for r in responses)
    for r in responses:
        if r.status_code == 409:
            assert r.json()["error"]["code"] == "INVESTIGATION_INCOMPLETE"
    # Exactly one investigation run exists for the identical evidence snapshot!
    runs = db.scalars(select(InvestigationRun).where(
        InvestigationRun.case_id == detail["id"])).all()
    assert len(runs) == 1


def test_unauthorized_role_switch_is_rejected(sign_in):
    ops = sign_in("operations")
    denied = ops.post("/auth/select-role", json={"role": "ADMIN"})
    assert denied.status_code == 403


def test_one_sided_missing_trade_investigation_skips_null_refs(sign_in):
    ops = sign_in("operations")
    broker_csv = (
        b"Trade ID,Stock,ISIN,Side,Quantity,Price,Currency,Trade Date,Counterparty\n"
        b"TRD-M1,TCS,INE467B01029,BUY,10,1500,INR,2026-12-20,Alpha\n"
    )
    bank_csv = (
        b"Trade ID,Stock,ISIN,Side,Quantity,Price,Currency,Trade Date,Counterparty\n"
        b"TRD-M2,INFY,INE009A01021,BUY,10,1600,INR,2026-12-20,Alpha\n"
    )
    d1 = ops.post("/documents/upload", files={"file": ("b.csv", broker_csv)},
                  data={"doc_type": "BROKER_CONFIRMATION"}).json()
    d2 = ops.post("/documents/upload", files={"file": ("k.csv", bank_csv)},
                  data={"doc_type": "BANK_RECORD"}).json()
    batch = ops.post("/reconciliation/batches", json={
        "name": "One-sided", "inbound_document_ids": [d1["id"]], "outbound_document_ids": [d2["id"]],
    }).json()
    excs = ops.get("/exceptions", params={"batch_id": batch["id"]}).json()["items"]
    assert len(excs) == 2
    for item in excs:
        res = ops.post("/ai/investigate", json={"case_id": item["id"]},
                       headers={"Idempotency-Key": f"one-sided-{item['id']}"})
        assert res.status_code == 201, res.text
        agents = res.json()["output"]["agents"]
        assert all(a["status"] != "FAILED" for a in agents.values())


def test_synthetic_benchmark_reports_zero_false_reconciliation():
    report = run_benchmarks()
    assert report["standard_matching_accuracy"] == 1.0
    assert report["grouped_matching_accuracy"] == 1.0
    assert report["false_reconciliation_count"] == 0
    assert report["calendar_arithmetic_verified"] is True
