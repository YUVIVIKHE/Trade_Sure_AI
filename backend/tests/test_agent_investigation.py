from sqlalchemy import select
from types import SimpleNamespace
from decimal import Decimal

from app.models import AgentExecution, InvestigationRun, Trade, WorkflowEvent
from app.services.agent_investigation import (AGENT_SPECS, AgentFinding, ReadOnlyToolRegistry,
                                              _agent_output, snapshot_hash)
from tests.conftest import upload


def _case(client):
    ids = []
    for name, kind in (("inbound_broker.xlsx", "BROKER_CONFIRMATION"),
                       ("outbound_bank.xlsx", "BANK_RECORD")):
        response = upload(client, name, kind)
        assert response.status_code == 201
        ids.append(response.json()["id"])
    batch = client.post("/reconciliation/batches", json={
        "name": "Agent test", "inbound_document_ids": [ids[0]], "outbound_document_ids": [ids[1]]})
    assert batch.status_code == 201
    cases = client.get("/exceptions", params={"page_size": 50}).json()["items"]
    return next(item for item in cases if item["trade_ref"] == "TRD003")


def test_seven_agent_execution_is_persisted_and_read_only(sign_in, db):
    admin = sign_in("admin")
    case = _case(admin)
    before = db.scalar(select(Trade.revision).order_by(Trade.revision.desc()).limit(1))
    response = admin.post("/ai/investigate", json={"case_id": case["id"]},
                          headers={"Idempotency-Key": "phase13-case-003"})
    assert response.status_code == 201, response.text
    output = response.json()["output"]
    assert output["execution_mode"] == "LOCAL_RULES"
    assert set(output["agents"]) == {spec[0] for spec in AGENT_SPECS}
    runs = db.scalars(select(InvestigationRun)).all()
    assert len(runs) == 1 and runs[0].status in {"COMPLETED", "NEEDS_HUMAN_REVIEW"}
    executions = db.scalars(select(AgentExecution).where(AgentExecution.run_id == runs[0].id)).all()
    assert len(executions) == 7
    by_key = {x.agent_key: x for x in executions}
    assert set(by_key) == {spec[0] for spec in AGENT_SPECS}
    for key, _, dependencies in AGENT_SPECS:
        for dependency in dependencies:
            assert by_key[dependency].completed_at <= by_key[key].started_at
    assert all(x.execution_mode == "LOCAL_RULES" and x.tool_summaries is not None for x in executions)
    assert sum(len(x.tool_summaries) for x in executions) >= 6
    assert db.scalar(select(WorkflowEvent.id).where(
        WorkflowEvent.case_id == case["id"], WorkflowEvent.event_type == "AGENT_TOOL_CALLED"))
    assert db.scalar(select(Trade.revision).order_by(Trade.revision.desc()).limit(1)) == before
    assert admin.get(f"/ai/investigations/{runs[0].id}").json()["stale"] is False


def test_agent_tool_registry_is_allowlisted(sign_in):
    admin = sign_in("admin")
    case = _case(admin)
    from app.services.workflow import get_case
    from app.core.db import SessionLocal

    with SessionLocal() as session:
        model_case = get_case(session, case["id"])
        registry = ReadOnlyToolRegistry()
        try:
            registry.call("arbitrary_sql", case=model_case, db=session)
            assert False, "unregistered tool must be rejected"
        except Exception as exc:
            assert getattr(exc, "status", None) == 403
        assert registry.calls == []


def test_role_without_ai_permission_cannot_start_investigation(sign_in):
    auditor = sign_in("auditor")
    response = auditor.post("/ai/investigate", json={"case_id": "not-a-real-case"})
    assert response.status_code == 403


def test_local_investigation_is_idempotent(sign_in, db):
    admin = sign_in("admin")
    case = _case(admin)
    first = admin.post("/ai/investigate", json={"case_id": case["id"]},
                       headers={"Idempotency-Key": "same-key"})
    second = admin.post("/ai/investigate", json={"case_id": case["id"]},
                        headers={"Idempotency-Key": "same-key"})
    assert first.status_code == second.status_code == 201
    assert first.json()["output"]["investigation_id"] == second.json()["output"]["investigation_id"]
    assert db.scalar(select(InvestigationRun.id)) is not None


def test_documented_inr_discrepancy_is_retrieved_without_llm_arithmetic():
    class Tool:
        def call(self, name, **kwargs):
            assert name == "financial_result"
            return {"exposure": format(case.result.exposure, "f"), "currency": "INR",
                    "differences": [{"field": "price", "bank_value": "1500", "broker_value": "1505"}],
                    "flags": [], "rules": [], "settlement_dates": [None, None]}

    case = SimpleNamespace(result=SimpleNamespace(
        id="result-1", exposure=Decimal("1000.00"), exposure_currency="INR",
        differences=[{"field": "price", "bank_value": "1500", "broker_value": "1505"}],
        financial_flags=[], bank_trade_id="bank-1", broker_trade_id="broker-1"))
    finding = _agent_output("discrepancy_analysis", Tool(), None, case, [], {})
    assert finding.values["exposure"] == "1000.00"
    assert finding.values["currency"] == "INR"


def test_identity_conflict_withholds_corrective_recommendation():
    case = SimpleNamespace(result=SimpleNamespace(id="r", exposure=Decimal("1000"),
        exposure_currency="INR", bank_trade_id="b", broker_trade_id="x", differences=[]))
    prior = {key: AgentFinding(agent_key=key, status=("NEEDS_HUMAN_REVIEW" if key == "trade_matching" else "COMPLETED"),
        summary="fixture", warnings=["ISIN differs"] if key == "trade_matching" else [])
        for key in ("document_analysis", "trade_matching", "discrepancy_analysis",
                    "settlement_validation", "risk_assessment", "evidence_retrieval")}
    result = _agent_output("resolution_recommendation", object(), None, case, [], prior)
    assert "Hold the corrective recommendation" in result.values["recommendation"]
    assert result.status == "NEEDS_HUMAN_REVIEW"


def test_unreviewed_extraction_blocks_supported_correction():
    class Tool:
        def call(self, name, **kwargs):
            return {"bank": {"price": "1500", "quantity": "200",
                             "validation_status": "NEEDS_REVIEW", "document_id": "bank-doc"},
                    "broker": {"price": "1505", "quantity": "200",
                               "validation_status": "VALID", "document_id": "broker-doc"},
                    "trade_ids": ["bank", "broker"]}

    case = SimpleNamespace(result=SimpleNamespace(id="r", trade_ref="TSP13-200",
        bank_trade_id="bank", broker_trade_id="broker", differences=[]))
    finding = _agent_output("document_analysis", Tool(), None, case, [], {})
    assert finding.status == "NEEDS_HUMAN_REVIEW"
    assert any("human extraction review is required" in m for m in finding.missing_evidence)


def test_evidence_snapshot_hash_changes_when_trade_version_changes():
    assert snapshot_hash({"trade_revision": 1}) != snapshot_hash({"trade_revision": 2})


def test_agent_result_contract_rejects_unstructured_extra_fields():
    from pydantic import ValidationError

    try:
        AgentFinding(agent_key="document_analysis", status="COMPLETED", summary="ok",
                     fabricated_total="INR 999999")
        assert False, "unknown result fields must be rejected"
    except ValidationError:
        pass
