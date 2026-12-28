"""Versioned Evidence Passport projection over authoritative application records."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import conflict, invalid, not_found
from ..models import (AiAnalysis, Amendment, Approval, AuditLog, Batch, Case, CaseEvent,
                      Document, EvidencePassportSnapshot, InvestigationRun, KnowledgeDocument,
                      Result, Trade, TradeCorrection, User, WorkflowEvent, now, uid)
from ..api.serialize import plain
from . import agent_investigation, audit, workflow
from .activity import emit
from .storage import storage

SCHEMA_VERSION = "2.0"
FINAL_CASE_STATES = {"RESOLVED", "CLOSED", "EXCLUDED", "ACCEPTED_UNRESOLVED"}
COMPARISON_FIELDS = ("trade_ref", "stock", "isin", "side", "quantity", "price", "currency",
                     "trade_date", "settlement_date", "counterparty", "trade_value")


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      default=str).encode("utf-8")


def checksum(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _plain_tree(value):
    if isinstance(value, dict):
        return {str(k): _plain_tree(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_tree(v) for v in value]
    if isinstance(value, (Decimal, date, datetime)):
        return plain(value)
    return value


def _user(db: Session, user_id: str | None) -> dict | None:
    user = db.get(User, user_id) if user_id else None
    if not user:
        return None
    return {"id": user.id, "name": user.full_name, "permanent_role": user.role}


def _decimal(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _same(a, b) -> bool:
    left, right = _decimal(a), _decimal(b)
    if left is not None and right is not None:
        return left == right
    return a == b


def _outcome(result: Result, case: Case | None) -> str:
    if not case:
        return "RECONCILED" if result.status == "MATCHED" else result.status
    verification = case.reverification or {}
    if case.status == "RESOLVED" and verification.get("state") == "RECONCILED":
        return "RECONCILED"
    if case.status == "ACCEPTED_UNRESOLVED":
        return "ACCEPTED_UNRESOLVED"
    if case.status in {"REVERIFICATION_FAILED", "REVERIFICATION_PENDING"}:
        return case.status
    return case.status


def _file_integrity(document: Document | KnowledgeDocument) -> dict:
    expected = document.sha256 or ""
    item = {"document_id": document.id, "expected_sha256": expected or None,
            "actual_sha256": None, "status": "MISSING"}
    if not expected or not document.storage_key:
        return item
    # Do not make an external object-store request as a side effect of viewing a passport.
    if get_settings().storage_backend != "local":
        item["status"] = "NOT_INDEPENDENTLY_VERIFIED"
        return item
    try:
        actual = hashlib.sha256(storage().get(document.storage_key)).hexdigest()
    except (OSError, ValueError, RuntimeError):
        return item
    item["actual_sha256"] = actual
    item["status"] = "VERIFIED" if actual == expected else "MISMATCH"
    return item


def _document_evidence(db: Session, trades: list[Trade], amendments: list[Amendment]) -> tuple[list, list, dict]:
    trade_ids = {item.id for item in trades}
    corrections = db.scalars(select(TradeCorrection).where(TradeCorrection.trade_id.in_(trade_ids))
                             .order_by(TradeCorrection.created_at, TradeCorrection.id)).all() if trade_ids else []
    correction_groups: dict[str, list] = {}
    for correction in corrections:
        correction_groups.setdefault(correction.trade_id, []).append(correction)
    documents = {item.document_id: item.document for item in trades}
    for amendment in amendments:
        doc = db.get(Document, amendment.document_id)
        if doc:
            documents[doc.id] = doc

    field_evidence = []
    for trade in trades:
        doc = trade.document
        raw = trade.raw or {}
        corrected = correction_groups.get(trade.id, [])
        corrections_by_field: dict[str, list] = {}
        for item in corrected:
            corrections_by_field.setdefault(item.field, []).append(item)
        fields = set(raw) | set(COMPARISON_FIELDS)
        fields = sorted(field for field in fields if not field.startswith("_") and field not in {"raw", "confidence"})
        for field in fields:
            changes = corrections_by_field.get(field, [])
            latest = changes[-1] if changes else None
            field_evidence.append({
                "trade_id": trade.id, "document_id": doc.id, "field": field,
                "original_extracted_value": _plain_tree(raw.get(field)),
                "reviewed_value": _plain_tree(getattr(trade, field, None)),
                "confidence": (trade.confidence or {}).get(field),
                "source_location": {"page": trade.page, "row": trade.row_no + 1,
                                    "granularity": "page_and_row"},
                "corrections": [{"id": c.id, "old_value": c.old_value,
                                 "new_value": c.new_value, "reason": c.reason,
                                 "source": c.source, "actor": _user(db, c.user_id),
                                 "at": c.created_at.isoformat()} for c in changes],
                "current_value": _plain_tree(getattr(trade, field, None)),
                "reviewed_by": _user(db, latest.user_id) if latest else None,
                "reviewed_at": latest.created_at.isoformat() if latest else None,
            })

    jobs = {}
    for doc in documents.values():
        from ..models import ProcessingJob
        jobs[doc.id] = [{"id": job.id, "stage": job.stage, "status": job.status,
                         "message": job.message, "at": job.at.isoformat()}
                        for job in db.scalars(select(ProcessingJob).where(
                            ProcessingJob.document_id == doc.id).order_by(ProcessingJob.at, ProcessingJob.id))]
    entries = []
    integrity = []
    for doc in sorted(documents.values(), key=lambda item: (item.uploaded_at, item.id)):
        check = _file_integrity(doc)
        integrity.append({"source_type": "document", **check})
        source_trades = [t for t in trades if t.document_id == doc.id]
        entries.append({"id": doc.id, "title": doc.filename, "filename": doc.filename,
                        "document_version": None, "version_label": "not recorded by source system",
                        "source_identifier": doc.id, "document_type": doc.doc_type,
                        "declared_type": doc.declared_type, "extraction_status": doc.status,
                        "original_file_sha256": doc.sha256, "integrity": check,
                        "uploaded_by": _user(db, doc.uploaded_by), "uploaded_at": doc.uploaded_at.isoformat(),
                        "page_count": doc.page_count, "processing_method": doc.method,
                        "processing_jobs": jobs.get(doc.id, []),
                        "source_rows": [{"trade_id": t.id, "direction": t.direction,
                                         "page": t.page, "row": t.row_no + 1,
                                         "validation_status": t.validation_status,
                                         "confidence": t.confidence or {}} for t in source_trades],
                        "preview_url": f"/documents/{doc.id}?passport_source=1",
                        "download_url": f"/documents/{doc.id}/download?inline=true"})
    return entries, field_evidence, {"items": integrity, "checked": get_settings().storage_backend == "local"}


def _citations(db: Session, investigations: list[dict]) -> list[dict]:
    found = []
    for run in investigations:
        for execution in run.get("agents", []):
            values = (execution.get("result") or {}).get("values") or {}
            for citation in values.get("policy_sources", []):
                document = db.get(KnowledgeDocument, citation.get("document_id"))
                current = bool(document and document.status == "APPROVED" and
                               document.version == citation.get("document_version"))
                source_check = _file_integrity(document) if document else {
                    "document_id": citation.get("document_id"), "expected_sha256": None,
                    "actual_sha256": None, "status": "MISSING"}
                found.append({**citation, "investigation_id": run["id"],
                              "agent_execution_id": execution["id"],
                              "source_status_now": document.status if document else "MISSING",
                              "source_approval_status_now": document.approval_status if document else "MISSING",
                              "current_version": current,
                              "historical_only": not current,
                              "fictional_source": bool(document and (document.source_reference or "").startswith("fictional://")),
                              "source_file_sha256": document.sha256 if document else None,
                              "source_integrity": source_check,
                              "source_url": f"/knowledge/{document.id}" if document else None})
    return found


def _approval_data(db: Session, case: Case | None, approvals: list[Approval]) -> list[dict]:
    output = []
    for approval in approvals:
        stale_reason = None
        if approval.payload.get("_evidence"):
            try:
                stale_reason = workflow._check_evidence(db, approval)
            except Exception:
                stale_reason = "evidence check unavailable"
        output.append({"id": approval.id, "kind": approval.kind, "status": approval.status,
                       "reason": approval.reason, "payload": _plain_tree(approval.payload),
                       "requested_by": _user(db, approval.requested_by),
                       "decided_by": _user(db, approval.decided_by),
                       # Active workspace was not persisted by the existing approval model.
                       "requesting_workspace_at_decision": None,
                       "deciding_workspace_at_decision": None,
                       "workspace_history_note": "Active operational workspace was not recorded by the source system.",
                       "requested_at": approval.requested_at.isoformat(),
                       "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
                       "decision_comment": approval.decision_comment,
                       "reviewed_evidence": approval.payload.get("_evidence", {}),
                       "stale": bool(approval.status == "STALE" or
                                     (approval.status == "PENDING" and stale_reason)),
                       "evidence_superseded_after_decision": bool(approval.status == "APPROVED" and stale_reason),
                       "evidence_current": not bool(stale_reason),
                       "stale_reason": stale_reason or (approval.decision_comment if approval.status == "STALE" else None),
                       "case_id": case.id if case else None})
    return output


def _amendments(db: Session, amendments: list[Amendment]) -> list[dict]:
    out = []
    for amendment in amendments:
        source = db.get(Trade, amendment.source_trade_id)
        target = db.get(Trade, amendment.target_trade_id)
        doc = db.get(Document, amendment.document_id)
        before = amendment.evidence_snapshot.get("values", {})
        original = (amendment.evidence_snapshot.get("target_values") or {})
        changed = [{"field": field, "previous": original.get(field), "new": before.get(field)}
                   for field in sorted(set(original) | set(before))
                   if original.get(field) != before.get(field)]
        out.append({"id": amendment.id, "case_id": amendment.case_id,
                    "target_trade_id": amendment.target_trade_id,
                    "source_trade_id": amendment.source_trade_id, "document_id": amendment.document_id,
                    "document_filename": doc.filename if doc else None,
                    "document_sha256": doc.sha256 if doc else None,
                    "source_location": ({"page": source.page, "row": source.row_no + 1,
                                         "granularity": "page_and_row"} if source else None),
                    "target_revision_at_link": amendment.evidence_snapshot.get("target_revision"),
                    "source_revision_at_link": amendment.evidence_snapshot.get("source_revision"),
                    "reason": amendment.reason, "status": amendment.status,
                    "created_by": _user(db, amendment.created_by),
                    "created_at": amendment.created_at.isoformat(),
                    "previous_values_available": bool(original), "changes": changed,
                    "source_values_at_link": before,
                    "current_target_values": _plain_tree({k: getattr(target, k, None)
                                                           for k in COMPARISON_FIELDS}) if target else None})
    return out


def build(db: Session, result_id: str) -> dict:
    result = db.get(Result, result_id)
    if not result:
        raise not_found("Reconciliation result")
    batch = db.get(Batch, result.batch_id)
    case = db.scalar(select(Case).where(Case.result_id == result.id))
    trades: list[Trade] = []
    for trade_id in [result.bank_trade_id, result.broker_trade_id, *(result.related_trade_ids or [])]:
        if trade_id and all(item.id != trade_id for item in trades):
            trade = db.get(Trade, trade_id)
            if trade:
                trades.append(trade)
    amendments_raw = list(db.scalars(select(Amendment).where(Amendment.case_id == case.id)
                                     .order_by(Amendment.created_at, Amendment.id))) if case else []
    documents, field_evidence, integrity = _document_evidence(db, trades, amendments_raw)

    bank_snapshot, broker_snapshot = result.bank_snapshot or {}, result.broker_snapshot or {}
    comparison = []
    for field in COMPARISON_FIELDS:
        left, right = bank_snapshot.get(field), broker_snapshot.get(field)
        if left is None and right is None:
            continue
        different = not _same(left, right)
        comparison.append({"field": field, "internal_value": left, "broker_value": right,
                           "match_status": "MISMATCH" if different else "MATCH",
                           "authoritative_difference": next((d for d in (result.differences or [])
                                                              if d.get("field") == field), None),
                           "rule_reference": {"rule_version": batch.rule_version,
                                              "engine_version": batch.engine_version,
                                              "triggered_rules": result.triggered_rules or []},
                           "evidence_references": [item for item in (
                               {"trade_id": result.bank_trade_id, "document_id": bank_snapshot.get("document_id")},
                               {"trade_id": result.broker_trade_id, "document_id": broker_snapshot.get("document_id")})
                               if item.get("trade_id") or item.get("document_id")]})

    same_currency = (not bank_snapshot.get("currency") or not broker_snapshot.get("currency") or
                     bank_snapshot.get("currency") == broker_snapshot.get("currency"))
    financial = {"currency": result.exposure_currency,
                 "internal": {"quantity": bank_snapshot.get("quantity"), "execution_price": bank_snapshot.get("price"),
                              "gross_trade_value": bank_snapshot.get("trade_value"),
                              "fees": bank_snapshot.get("fees", bank_snapshot.get("fee")),
                              "taxes": bank_snapshot.get("taxes", bank_snapshot.get("tax")),
                              "net_value": bank_snapshot.get("net_value", bank_snapshot.get("net_amount"))},
                 "broker": {"quantity": broker_snapshot.get("quantity"), "execution_price": broker_snapshot.get("price"),
                            "gross_trade_value": broker_snapshot.get("trade_value"),
                            "fees": broker_snapshot.get("fees", broker_snapshot.get("fee")),
                            "taxes": broker_snapshot.get("taxes", broker_snapshot.get("tax")),
                            "net_value": broker_snapshot.get("net_value", broker_snapshot.get("net_amount"))},
                 "initial_discrepancy": plain(result.exposure), "remaining_discrepancy": None,
                 "reverification_discrepancy": None, "financial_flags": result.financial_flags or [],
                 "currency_comparable": same_currency,
                 "calculation_source": "stored deterministic reconciliation result and exact-decimal source snapshots",
                 "settlement_ready": False}
    if not same_currency:
        financial["currency_comparable"] = False
    if case and case.reverification:
        verification = case.reverification
        financial["remaining_discrepancy"] = verification.get("exposure")
        financial["reverification_discrepancy"] = verification.get("exposure")
        financial["financial_flags"] = list(dict.fromkeys([*(result.financial_flags or []),
                                                              *(verification.get("financial_flags") or [])]))
        financial["settlement_ready"] = (verification.get("state") == "RECONCILED" and
                                           not verification.get("blocking_conditions"))

    investigation_rows = list(db.scalars(select(InvestigationRun).where(
        InvestigationRun.case_id == case.id).order_by(InvestigationRun.created_at, InvestigationRun.id))) if case else []
    investigations = [agent_investigation.serialize_run(db, run) for run in investigation_rows]
    knowledge_citations = _citations(db, investigations)
    approvals_raw = list(db.scalars(select(Approval).where(Approval.case_id == case.id)
                                    .order_by(Approval.requested_at, Approval.id))) if case else []
    approvals = _approval_data(db, case, approvals_raw)
    amendment_history = _amendments(db, amendments_raw)

    from . import history, risk, settlement
    from ..models import BrokerMessage

    settle_hist = settlement.history(db, result.id)
    settle_latest = settle_hist[0] if settle_hist else settlement.assess_result(db, result.id, persist=False)
    settlement_block = {
        "status": settle_latest["readiness_status"],
        "readiness_status": settle_latest["readiness_status"],
        "actual_settlement_status": settle_latest["actual_settlement_status"],
        "ssi_id": settle_latest.get("ssi_id"),
        "ssi_version": settle_latest.get("ssi_version"),
        "calendar_id": settle_latest.get("calendar_id"),
        "calendar_version": settle_latest.get("calendar_version"),
        "blocking_reasons": settle_latest.get("blocking_reasons", []),
        "checks": settle_latest.get("checks", []),
        "summary": settle_latest.get("summary", ""),
        "history_count": len(settle_hist),
        "available_fields": {
            "trade_date": bank_snapshot.get("trade_date"),
            "settlement_date": bank_snapshot.get("settlement_date"),
            "blocking_conditions": (case.reverification or {}).get("blocking_conditions", []) if case else [],
        },
        "no_real_settlement_note": "Readiness is reported separately from actual settlement; no funds/securities transfer occurred.",
    }
    risk_hist = risk.history(db, result.id)
    risk_latest = risk_hist[0] if risk_hist else risk.assess_result(db, result.id, persist=False)
    risk_block = {**risk_latest, "history_count": len(risk_hist)}
    broker_msgs = list(db.scalars(select(BrokerMessage).where(
        BrokerMessage.case_id == case.id).order_by(BrokerMessage.created_at.desc()).limit(25))) if case else []
    comms_block = [{
        "id": m.id, "direction": m.direction, "channel": m.channel,
        "status": m.status, "message_id": m.message_id,
        "from_address": m.from_address, "to_address": m.to_address,
        "subject": m.subject, "correlation_status": m.correlation_status,
        "attachment_count": len(m.attachments or []),
        "sent_at": m.sent_at.isoformat() if m.sent_at else None,
        "received_at": m.received_at.isoformat() if m.received_at else None,
    } for m in broker_msgs]
    historical_block = history.similar_resolutions(db, result_id=result.id, limit=3)
    responsible = _user(db, case.assignee_id) if case and case.assignee_id else None
    outcome = _outcome(result, case)

    audit_ids = {result.id, result.batch_id}
    if case:
        audit_ids.add(case.id)
    audit_ids.update(item.id for item in trades)
    audit_ids.update(item["id"] for item in documents)
    audit_ids.update(item["id"] for item in approvals)
    audit_ids.update(item["id"] for item in amendment_history)
    audit_ids.update(item["id"] for item in investigations)
    audits = db.scalars(select(AuditLog).where(AuditLog.entity_id.in_(audit_ids),
                                                ~AuditLog.action.like("passport.%"))
                        .order_by(AuditLog.at, AuditLog.id)).all() if audit_ids else []
    events_query = select(WorkflowEvent)
    if case:
        events_query = events_query.where(WorkflowEvent.case_id == case.id)
    else:
        events_query = events_query.where(WorkflowEvent.batch_id == result.batch_id)
    workflow_events = list(db.scalars(events_query.order_by(WorkflowEvent.at, WorkflowEvent.id)))
    case_events = list(db.scalars(select(CaseEvent).where(CaseEvent.case_id == case.id)
                                  .order_by(CaseEvent.at, CaseEvent.id))) if case else []
    timeline = [{"id": item.id, "type": item.event_type, "stage": item.stage,
                 "status": item.status, "message": item.message, "actor": _user(db, item.actor_id),
                 "at": item.at.isoformat(), "source": "workflow_event"} for item in workflow_events]
    timeline.extend({"id": item.id, "type": item.kind, "stage": "CASE",
                     "status": "RECORDED", "message": item.message,
                     "actor": _user(db, item.user_id), "at": item.at.isoformat(), "source": "case_event"}
                    for item in case_events)
    timeline.sort(key=lambda item: (item["at"], item["id"]))

    result_snapshot = {"result_id": result.id, "batch_id": result.batch_id,
                       "status": result.status, "bank_snapshot": bank_snapshot,
                       "broker_snapshot": broker_snapshot, "differences": result.differences,
                       "financial_flags": result.financial_flags, "exposure": plain(result.exposure),
                       "currency": result.exposure_currency, "rule_version": batch.rule_version,
                       "engine_version": batch.engine_version}
    integrity_items = list(integrity["items"])
    integrity_items.append({"source_type": "reconciliation_result", "source_id": result.id,
                            "status": "NOT_INDEPENDENTLY_VERIFIED",
                            "sha256": checksum(_plain_tree(result_snapshot))})
    integrity_items.extend({"source_type": "investigation", "source_id": run["id"],
                            "status": "NOT_INDEPENDENTLY_VERIFIED" if run["evidence_hash"] else "MISSING",
                            "sha256": run["evidence_hash"]} for run in investigations)
    integrity_items.extend({"source_type": "knowledge_citation", "source_id": citation["chunk_id"],
                            "document_id": citation["document_id"],
                            "status": citation["source_integrity"]["status"],
                            "source_file_sha256": citation.get("source_file_sha256"),
                            "sha256": checksum({key: citation.get(key) for key in (
                                "document_id", "document_version", "chunk_id", "source_location", "excerpt")})}
                           for citation in knowledge_citations)
    statuses = {item["status"] for item in integrity_items}
    integrity_status = ("MISMATCH" if "MISMATCH" in statuses else
                        "MISSING_EVIDENCE" if "MISSING" in statuses else
                        "NOT_INDEPENDENTLY_VERIFIED" if "NOT_INDEPENDENTLY_VERIFIED" in statuses else
                        "VERIFIED")
    manifest = {"schema_version": SCHEMA_VERSION, "result_id": result.id,
                "case_id": case.id if case else None, "generated_at": None,
                "items": integrity_items,
                "references": {"documents": [{"id": d["id"], "sha256": d["original_file_sha256"],
                                                "version": d["document_version"]} for d in documents],
                               "trade_snapshots": [{"trade_id": result.bank_trade_id, "side": "internal",
                                                    "snapshot_sha256": checksum(bank_snapshot)},
                                                   {"trade_id": result.broker_trade_id, "side": "broker",
                                                    "snapshot_sha256": checksum(broker_snapshot)}],
                               "result_id": result.id,
                               "investigations": [{"id": r["id"], "evidence_hash": r["evidence_hash"]}
                                                  for r in investigations],
                               "knowledge_citations": [{"document_id": c["document_id"],
                                                        "version": c["document_version"], "chunk_id": c["chunk_id"],
                                                        "document_sha256": c.get("source_file_sha256"),
                                                        "source_integrity": c["source_integrity"]["status"]}
                                                       for c in knowledge_citations],
                               "approvals": [{"id": a["id"], "reviewed_evidence": a["reviewed_evidence"]}
                                             for a in approvals],
                               "amendments": [{"id": a["id"], "document_sha256": a["document_sha256"]}
                                              for a in amendment_history],
                               "reverification_history": (case.reverification or {}).get("history", []) if case else [],
                               "audit_references": [item.id for item in audits],
                               "workflow_event_references": [item.id for item in workflow_events
                                                             if item.stage != "EVIDENCE_PASSPORT"] +
                                                            [item.id for item in case_events]}}
    manifest_sha = checksum(manifest)

    return {"schema_version": SCHEMA_VERSION, "passport_id": f"TP-{result.id}",
            "projection_kind": "CURRENT_MUTABLE_PROJECTION", "generated_at": now().isoformat(),
            "identity": {"result_id": result.id, "case_id": case.id if case else None,
                         "batch_id": result.batch_id, "trade_id": result.trade_ref,
                         "security": result.stock, "isin": broker_snapshot.get("isin") or bank_snapshot.get("isin"),
                         "direction": broker_snapshot.get("side") or bank_snapshot.get("side"),
                         "currency": result.exposure_currency or broker_snapshot.get("currency") or bank_snapshot.get("currency"),
                         "broker": result.counterparty or broker_snapshot.get("counterparty"),
                         "trade_date": plain(result.trade_date),
                         "settlement_date": broker_snapshot.get("settlement_date") or bank_snapshot.get("settlement_date"),
                         "missing_fields": [name for name, value in (("isin", broker_snapshot.get("isin") or bank_snapshot.get("isin")),
                             ("trade_date", result.trade_date), ("settlement_date", broker_snapshot.get("settlement_date") or bank_snapshot.get("settlement_date"))) if not value]},
            "summary": {"reconciliation_status": result.status, "workflow_status": case.status if case else None,
                        "workflow_stage": case.status if case else ("RECONCILED" if result.status == "MATCHED" else "OPEN"),
                        "final_outcome": outcome,
                        "settlement_ready": financial["settlement_ready"],
                        "responsible_operator": responsible,
                        "last_modified_at": max([batch.created_at, *([case.updated_at] if case else []),
                                                 *(trade.processed_at for trade in trades),
                                                 *(item.created_at for item in amendments_raw),
                                                 *(item.requested_at for item in approvals_raw),
                                                 *(item.created_at for item in investigation_rows)]).isoformat(),
                        "document_references": len(documents), "investigation_runs": len(investigations),
                        "approval_decisions": sum(item.status != "PENDING" for item in approvals_raw)},
            "broker_confirmation": {"trade_id": result.broker_trade_id,
                                    "document_id": broker_snapshot.get("document_id"),
                                    "snapshot": broker_snapshot},
            "internal_trade_record": {"trade_id": result.bank_trade_id,
                                       "document_id": bank_snapshot.get("document_id"),
                                       "snapshot": bank_snapshot},
            "documents": documents, "extraction_field_evidence": field_evidence,
            "trade_comparison": {"fields": comparison, "matching_rules": batch.rule_snapshot,
                                 "rule_version": batch.rule_version,
                                 "engine_version": batch.engine_version,
                                 "ambiguous_trade_ids": result.related_trade_ids or [],
                                 "selected_trade_ids": [item for item in (result.bank_trade_id, result.broker_trade_id) if item],
                                 "rejected_candidate_trade_ids": []},
            "financial_evidence": financial, "settlement_validation": settlement_block,
            "risk_assessment": risk_block,
            "broker_communications": comms_block,
            "historical_evidence": historical_block,
            "exception": ({"id": case.id, "status": case.status,
                           "assigned_to": responsible, "resolution_notes": case.resolution_notes,
                           "updated_at": case.updated_at.isoformat()} if case else None),
            "investigations": investigations, "knowledge_citations": knowledge_citations,
            "approvals": approvals, "amendments": amendment_history,
            "reverification": _plain_tree(case.reverification or {}) if case else None,
            "final_reconciliation": {"result_id": result.id, "original_result_status": result.status,
                                     "outcome": outcome, "latest_reverification": (case.reverification or {}).get("state") if case else None,
                                     "history": (case.reverification or {}).get("history", []) if case else []},
            "timeline": timeline,
            "audit_references": [{"id": item.id, "action": item.action, "entity": item.entity,
                                  "entity_id": item.entity_id, "actor": _user(db, item.user_id),
                                  "at": item.at.isoformat()} for item in audits],
            "evidence_integrity": {"status": integrity_status, "checks": integrity_items,
                                   "manifest_sha256": manifest_sha,
                                   "not_tamper_proof": True,
                                   "scope_note": "Hashes compare available stored evidence; they do not establish tamper-proof storage, signatures or independent notarization."},
            "manifest": manifest}


def _snapshot_integrity(snapshot: EvidencePassportSnapshot) -> dict:
    actual_manifest = checksum(snapshot.manifest)
    actual_payload = checksum(snapshot.payload)
    matches = actual_manifest == snapshot.manifest_sha256 and actual_payload == snapshot.payload_sha256
    return {"status": "VERIFIED" if matches else "MISMATCH",
            "expected_sha256": snapshot.manifest_sha256, "actual_sha256": actual_manifest,
            "expected_payload_sha256": snapshot.payload_sha256,
            "actual_payload_sha256": actual_payload, "not_tamper_proof": True}


def finalize(db: Session, user: User, result_id: str) -> EvidencePassportSnapshot:
    result = db.scalar(select(Result).where(Result.id == result_id).with_for_update())
    if not result:
        raise not_found("Reconciliation result")
    case = db.scalar(select(Case).where(Case.result_id == result.id).with_for_update())
    if case and case.status not in FINAL_CASE_STATES:
        raise conflict("Only a finalized workflow outcome can be snapshotted")
    if not case and result.status != "MATCHED":
        raise conflict("An unmatched result needs a finalized exception outcome before snapshotting")
    projection = build(db, result.id)
    manifest = projection["manifest"]
    digest = checksum(manifest)
    # An identical finalization request is an idempotent replay.
    same = db.scalar(select(EvidencePassportSnapshot).where(
        EvidencePassportSnapshot.result_id == result.id,
        EvidencePassportSnapshot.manifest_sha256 == digest).order_by(EvidencePassportSnapshot.version.desc()).limit(1))
    if same:
        return same
    version = (db.scalar(select(EvidencePassportSnapshot.version).where(
        EvidencePassportSnapshot.result_id == result.id).order_by(
            EvidencePassportSnapshot.version.desc()).limit(1)) or 0) + 1
    snapshot = EvidencePassportSnapshot(id=uid(), result_id=result.id, case_id=case.id if case else None,
        version=version, schema_version=SCHEMA_VERSION, outcome=projection["summary"]["final_outcome"],
        payload=_plain_tree(projection), manifest=manifest, manifest_sha256=digest,
        payload_sha256=checksum(_plain_tree(projection)),
        created_by=user.id, created_at=now())
    db.add(snapshot)
    emit(db, actor_id=user.id, case_id=case.id if case else None, batch_id=result.batch_id,
         stage="EVIDENCE_PASSPORT", event_type="PASSPORT_SNAPSHOT_GENERATED", status="DONE",
         message=f"Finalized Evidence Passport snapshot v{version} generated",
         dedup_key=f"passport:{result.id}:snapshot:{version}", related_type="passport_snapshot",
         related_id=snapshot.id, details={"version": version, "manifest_sha256": digest,
                                           "outcome": snapshot.outcome})
    audit.record(db, user, "passport.snapshot.create", "passport_snapshot", snapshot.id,
                 result_id=result.id, version=version, manifest_sha256=digest)
    db.commit()
    return snapshot


def snapshot_dict(snapshot: EvidencePassportSnapshot) -> dict:
    return {"id": snapshot.id, "result_id": snapshot.result_id, "case_id": snapshot.case_id,
            "version": snapshot.version, "schema_version": snapshot.schema_version,
            "outcome": snapshot.outcome, "payload": snapshot.payload,
            "manifest": snapshot.manifest, "manifest_sha256": snapshot.manifest_sha256,
            "payload_sha256": snapshot.payload_sha256,
            "created_by": snapshot.created_by, "created_at": snapshot.created_at.isoformat(),
            "integrity_verification": _snapshot_integrity(snapshot)}


def verify(db: Session, user: User, result_id: str) -> dict:
    passport = build(db, result_id)
    status = passport["evidence_integrity"]["status"]
    case_id = passport["identity"]["case_id"]
    emit(db, actor_id=user.id, case_id=case_id, batch_id=passport["identity"]["batch_id"],
         stage="EVIDENCE_PASSPORT", event_type="PASSPORT_INTEGRITY_CHECK_COMPLETED",
         status="DONE", message=f"Passport integrity check completed: {status.lower().replace('_', ' ')}",
         dedup_key=f"passport:{result_id}:integrity:{uid()}", related_type="evidence_passport",
         related_id=result_id, details={"status": status,
                                        "mismatch_count": sum(x["status"] == "MISMATCH" for x in passport["evidence_integrity"]["checks"]),
                                        "missing_count": sum(x["status"] == "MISSING" for x in passport["evidence_integrity"]["checks"])})
    if status == "MISMATCH":
        emit(db, actor_id=user.id, case_id=case_id, batch_id=passport["identity"]["batch_id"],
             stage="EVIDENCE_PASSPORT", event_type="PASSPORT_EVIDENCE_MISMATCH_DETECTED",
             status="NEEDS_REVIEW", message="Passport evidence hash mismatch detected",
             dedup_key=f"passport:{result_id}:mismatch:{uid()}", related_type="evidence_passport",
             related_id=result_id, details={"mismatches": [x["document_id"] for x in passport["evidence_integrity"]["checks"] if x["status"] == "MISMATCH"]})
    if status == "MISSING_EVIDENCE":
        emit(db, actor_id=user.id, case_id=case_id, batch_id=passport["identity"]["batch_id"],
             stage="EVIDENCE_PASSPORT", event_type="PASSPORT_MISSING_EVIDENCE_DETECTED",
             status="NEEDS_REVIEW", message="Passport has missing source evidence",
             dedup_key=f"passport:{result_id}:missing:{uid()}", related_type="evidence_passport",
             related_id=result_id, details={"missing_count": sum(x["status"] == "MISSING" for x in passport["evidence_integrity"]["checks"])})
    audit.record(db, user, "passport.integrity.verify", "evidence_passport", result_id, status=status)
    db.commit()
    return passport["evidence_integrity"]


def export_bytes(passport: dict, format_name: str) -> tuple[bytes, str, str]:
    trade_ref = re.sub(r"[^A-Za-z0-9._-]+", "_", str(passport["identity"]["trade_id"]))[:64] or "trade"
    safe_name = f"tradesure_passport_{trade_ref}"
    if format_name == "json":
        return canonical_bytes(passport), "application/json", f"{safe_name}.json"
    if format_name == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(("Evidence Passport", "Value"))
        for key, value in (("Passport ID", passport["passport_id"]),
                           ("Trade ID", passport["identity"]["trade_id"]),
                           ("Security", passport["identity"]["security"]),
                           ("ISIN", passport["identity"]["isin"]),
                           ("Currency", passport["identity"]["currency"]),
                           ("Reconciliation status", passport["summary"]["reconciliation_status"]),
                           ("Workflow status", passport["summary"]["workflow_status"]),
                           ("Final outcome", passport["summary"]["final_outcome"]),
                           ("Initial discrepancy", passport["financial_evidence"]["initial_discrepancy"]),
                           ("Remaining discrepancy", passport["financial_evidence"]["remaining_discrepancy"]),
                           ("Integrity status", passport["evidence_integrity"]["status"]),
                           ("Manifest SHA-256", passport["evidence_integrity"]["manifest_sha256"])):
            value = "" if value is None else str(value)
            writer.writerow((key, "'" + value if value and value[0] in "=+-@\t\r" else value))
        return out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", f"{safe_name}.csv"
    if format_name != "pdf":
        raise invalid("format must be json, csv or pdf")
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib import colors

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title="TradeSure Evidence Passport")
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize = 8
    body.leading = 10
    rows = [("Passport", passport["passport_id"]),
            ("Trade / security", f"{passport['identity']['trade_id']} / {passport['identity']['security'] or 'Not recorded'}"),
            ("ISIN / direction", f"{passport['identity']['isin'] or 'Not recorded'} / {passport['identity']['direction'] or 'Not recorded'}"),
            ("Broker", passport["identity"]["broker"] or "Not recorded"),
            ("Reconciliation", passport["summary"]["reconciliation_status"]),
            ("Workflow", passport["summary"]["workflow_status"] or "No exception case"),
            ("Final outcome", passport["summary"]["final_outcome"]),
            ("Initial discrepancy", f"{passport['financial_evidence']['initial_discrepancy']} {passport['identity']['currency'] or ''}"),
            ("Remaining discrepancy", str(passport["financial_evidence"]["remaining_discrepancy"])),
            ("Evidence integrity", passport["evidence_integrity"]["status"]),
            ("Manifest SHA-256", passport["evidence_integrity"]["manifest_sha256"])]
    table = Table([[Paragraph(escape(str(k)), body), Paragraph(escape(str(v)), body)] for k, v in rows],
                  colWidths=[42 * mm, 140 * mm])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#c7d0dd")),
                               ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#edf2f7")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story = [Paragraph("TradeSure AI — Trade Evidence Passport", styles["Title"]),
             Paragraph("Generated from saved reconciliation and workflow evidence. Hashes do not establish tamper-proof storage or independent notarization.", body),
             Spacer(1, 8), table,
             Spacer(1, 8), Paragraph("Document and evidence references", styles["Heading2"])]
    for item in passport["documents"]:
        story.append(Paragraph(escape(f"{item['filename']} · {item['id']} · SHA-256 {item['original_file_sha256']} · {item['integrity']['status']}"), body))
    story.append(Paragraph("Investigation runs and citations", styles["Heading2"]))
    for run in passport["investigations"]:
        story.append(Paragraph(escape(f"{run['id']} · {run['status']} · {run['execution_mode']} · stale={run['stale']}"), body))
    for citation in passport["knowledge_citations"]:
        story.append(Paragraph(escape(f"{citation['document_title']} v{citation['document_version']} · {citation['chunk_id']} · {citation['source_location']} · {citation['retrieval_mode']} · {citation['excerpt']}"), body))
    story.append(Paragraph("Approval and amendment history", styles["Heading2"]))
    for item in passport["approvals"]:
        story.append(Paragraph(escape(f"Approval {item['id']} · {item['kind']} · {item['status']} · requested by {((item['requested_by'] or {}).get('name'))}"), body))
    for item in passport["amendments"]:
        story.append(Paragraph(escape(f"Amendment {item['id']} · {item['status']} · {item['reason']}"), body))
    doc.build(story)
    return out.getvalue(), "application/pdf", f"{safe_name}.pdf"
