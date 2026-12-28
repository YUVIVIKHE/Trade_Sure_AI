"""Exception lifecycle, maker-checker approvals and tickets."""
import hashlib
import json
from datetime import date, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.errors import conflict, forbidden, invalid, not_found
from ..models import (AiAnalysis, Amendment, Approval, Case, CaseEvent, Document, RuleSet, Ticket, Trade,
                      TradeCorrection, User, UserRoleGrant, now, uid)
from ..engine import matching
from ..engine.rules import RuleConfig
from . import activity, audit, reconciliation, trades

CASE_STATUSES = ("OPEN", "ASSIGNED", "IN_PROGRESS", "PENDING_BROKER", "PENDING_APPROVAL",
                 "RESOLVED", "CLOSED")
CLOSED = ("RESOLVED", "CLOSED")
APPROVAL_KINDS = ("ACCEPT_EXCEPTION", "AMEND_TRADE", "AMEND_CONFIRMATION", "EXCLUDE_TRADE")
DUE_DAYS = {"HIGH": 1, "MEDIUM": 3, "LOW": 5}  # demonstration settings


def get_case(db: Session, case_id: str, lock: bool = False) -> Case:
    query = select(Case).where(Case.id == case_id)
    case = db.scalar(query.with_for_update() if lock else query)
    if not case:
        raise not_found("Exception")
    return case


def event(db: Session, case: Case, user: User | None, kind: str, message: str) -> None:
    record = CaseEvent(case_id=case.id, user_id=user.id if user else None, kind=kind,
                       message=message)
    db.add(record)
    event_id = uid()
    stage = ("AI_INVESTIGATION" if kind == "AI" else
             "APPROVAL" if kind.startswith("APPROVAL") or kind in ("APPROVED", "REJECTED")
             else "REVERIFICATION" if kind in ("REVERIFIED", "REVERIFICATION_FAILED")
             else "AMENDMENT" if kind.startswith("AMENDMENT") else "EXCEPTION")
    activity.emit(db, case_id=case.id, actor_id=user.id if user else None, stage=stage,
                  event_type=kind,
                  status=("WAITING_INPUT" if kind == "APPROVAL_REQUESTED" else
                          "FAILED" if "FAILED" in kind or kind == "REJECTED" else "DONE"),
                  message=message, dedup_key=f"case-event:{event_id}",
                  related_type="case", related_id=case.id)


def _assignable(db: Session, user_id: str) -> User:
    person = db.get(User, user_id)
    assignable_roles = ("ADMIN", "TRADE_OPERATIONS", "RECONCILIATION_SPECIALIST",
                        "EXCEPTION_INVESTIGATOR", "SUPERVISOR")
    has_workspace = person and db.scalar(select(UserRoleGrant.role_name).where(
        UserRoleGrant.user_id == person.id, UserRoleGrant.role_name.in_(assignable_roles)).limit(1))
    if not person or not person.is_active or not has_workspace:
        raise invalid("Work can only be assigned to an active operational workspace or admin")
    return person


def _editable(case: Case) -> None:
    if case.status == "PENDING_APPROVAL":
        raise conflict("This exception is waiting for approval")
    if case.status == "REVERIFICATION_PENDING":
        raise conflict("The approved correction must be reverified before another action")
    if case.status == "EXCLUDED":
        raise conflict("An excluded trade cannot be changed through this exception")
    if case.status == "CLOSED":
        raise conflict("This exception is closed")


def assign(db: Session, user: User, case_id: str, assignee_id: str) -> Case:
    case = get_case(db, case_id, lock=True)
    _editable(case)
    person = _assignable(db, assignee_id)
    case.assignee_id = person.id
    if case.status == "OPEN":
        case.status = "ASSIGNED"
    event(db, case, user, "ASSIGNED", f"Assigned to {person.full_name}")
    audit.record(db, user, "exception.assign", "exception", case.id, assignee=person.email)
    db.commit()
    return case


def update_case(db: Session, user: User, case_id: str, status: str | None, note: str | None) -> Case:
    case = get_case(db, case_id, lock=True)
    _editable(case)
    if status and status != case.status:
        allowed = ("IN_PROGRESS", "PENDING_BROKER") if case.status != "RESOLVED" else ("CLOSED",
                                                                                     "IN_PROGRESS")
        if status not in allowed:
            raise invalid(f"Cannot move from {case.status} to {status} here; allowed: {allowed}")
        event(db, case, user, "STATUS", f"{case.status} -> {status}")
        case.status = status
    if note:
        event(db, case, user, "NOTE", note)
    audit.record(db, user, "exception.update", "exception", case.id, status=status, note=bool(note))
    db.commit()
    return case


def resolve(db: Session, user: User, case_id: str, notes: str) -> Case:
    """Low-priority business acceptance is not financial reconciliation."""
    case = get_case(db, case_id, lock=True)
    _editable(case)
    if case.status == "RESOLVED":
        raise conflict("Already resolved")
    if case.result.priority in ("HIGH", "MEDIUM"):
        raise conflict(f"{case.result.priority.title()}-priority exceptions need approval. "
                       "Submit an approval request.", "APPROVAL_REQUIRED")
    case.status, case.resolution_notes = "ACCEPTED_UNRESOLVED", notes
    event(db, case, user, "ACCEPTED_UNRESOLVED", notes)
    audit.record(db, user, "exception.accept_unresolved", "exception", case.id, notes=notes,
                 exposure=str(case.result.exposure), currency=case.result.exposure_currency)
    db.commit()
    return case


def request_approval(db: Session, user: User, case_id: str, kind: str, payload: dict,
                     reason: str) -> Approval:
    if kind not in APPROVAL_KINDS:
        raise invalid(f"kind must be one of {APPROVAL_KINDS}")
    case = get_case(db, case_id, lock=True)
    _editable(case)
    if case.status == "RESOLVED":
        raise conflict("Already resolved")
    result = case.result
    evidence_trades = set(case.result.related_trade_ids)
    if case.result.bank_trade_id:
        evidence_trades.add(case.result.bank_trade_id)
    if case.result.broker_trade_id:
        evidence_trades.add(case.result.broker_trade_id)
    if kind != "ACCEPT_EXCEPTION":
        linked = {result.bank_trade_id, result.broker_trade_id, *result.related_trade_ids}
        if kind == "AMEND_TRADE":
            if payload.get("trade_id") not in linked:
                raise invalid("trade_id must be one of the records behind this exception")
            trades.validate_changes(db, trades.get_locked(db, payload["trade_id"]),
                                    payload.get("changes"))
        elif kind == "EXCLUDE_TRADE":
            if payload.get("trade_id") not in linked:
                raise invalid("trade_id must be one of the records behind this exception")
        elif kind == "AMEND_CONFIRMATION":
            amendment = db.get(Amendment, payload.get("amendment_id"))
            if not amendment or amendment.case_id != case.id:
                raise invalid("amendment_id must refer to evidence linked to this exception")
            if amendment.status != "LINKED":
                raise conflict("This amendment has already been used in an approved action")
            evidence_trades.add(amendment.source_trade_id)
            payload = {**payload, "trade_id": amendment.target_trade_id}
        else:
            raise invalid("Unsupported approval kind")
    batch = db.get(reconciliation.Batch, result.batch_id)
    evidence = {
        "result_id": result.id,
        "batch_id": result.batch_id,
        "rule_version": batch.rule_version,
        "trades": {},
        "documents": {},
    }
    investigation = db.scalar(select(AiAnalysis).where(AiAnalysis.case_id == case.id)
                              .order_by(AiAnalysis.created_at.desc()).limit(1))
    evidence["investigation"] = ({"id": investigation.id,
                                  "hash": _json_hash({"output": investigation.output,
                                                      "sources": investigation.sources})}
                                 if investigation else None)
    for trade_id in sorted(evidence_trades):
        trade = trades.get_locked(db, trade_id)
        doc = trade.document
        evidence["trades"][trade_id] = {
            "revision": trade.revision or 1,
            "document_id": doc.id,
            "sha256": doc.sha256,
            "values_hash": _values_hash(trade),
            "excluded": trade.excluded,
        }
        evidence["documents"][doc.id] = doc.sha256
    if kind == "AMEND_CONFIRMATION":
        amendment = db.get(Amendment, payload["amendment_id"])
        source = trades.get_locked(db, amendment.source_trade_id)
        evidence["amendment"] = {"id": amendment.id,
                                 "snapshot_hash": _values_hash(source),
                                 "source_revision": source.revision or 1}
    payload = {**payload, "_evidence": evidence}
    approval = Approval(case_id=case.id, kind=kind, payload={**payload, "previous_status": case.status},
                        reason=reason, requested_by=user.id)
    db.add(approval)
    case.status = "PENDING_APPROVAL"
    event(db, case, user, "APPROVAL_REQUESTED", f"{kind}: {reason}")
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("An approval request is already pending") from exc
    audit.record(db, user, "approval.request", "approval", approval.id, kind=kind, payload=payload)
    db.commit()
    return approval


def _values_hash(trade: Trade) -> str:
    value = {**trades.documents.canonical_values(trade), "excluded": trade.excluded,
             "validation_status": trade.validation_status}
    return _json_hash(value)


def _json_hash(value: dict) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def link_amendment(db: Session, user: User, case_id: str, document_id: str,
                   source_trade_id: str, reason: str) -> Amendment:
    case = get_case(db, case_id, lock=True)
    _editable(case)
    target_id = case.result.broker_trade_id
    if not target_id:
        raise invalid("This exception has no broker confirmation row to amend")
    document = db.get(Document, document_id)
    source = trades.get_locked(db, source_trade_id)
    if (not document or document.status != "EXTRACTED" or
            document.doc_type != "BROKER_CONFIRMATION" or source.document_id != document_id or
            source.direction != "INBOUND"):
        raise invalid("Choose a processed broker confirmation row from its source document")
    target = trades.get_locked(db, target_id)
    # A version may change financial fields, but must retain the identity of this case.
    identity = ("trade_ref", "isin", "side", "currency", "counterparty", "trade_date",
                "settlement_date")
    old, new = trades.documents.canonical_values(target), trades.documents.canonical_values(source)
    mismatched = [key for key in identity if old[key] != new[key]]
    if mismatched:
        raise invalid("This amendment does not identify the same trade", mismatched)
    existing = db.scalar(select(Amendment).where(
        Amendment.case_id == case.id, Amendment.document_id == document_id,
        Amendment.source_trade_id == source_trade_id))
    if existing:
        raise conflict("This amendment evidence is already linked to the exception")
    amendment = Amendment(case_id=case.id, target_trade_id=target.id, document_id=document.id,
                          source_trade_id=source.id,
                          evidence_snapshot={"target_revision": target.revision or 1,
                                             "source_revision": source.revision or 1,
                                             "document_sha256": document.sha256,
                                             "values": new},
                          reason=reason, created_by=user.id)
    db.add(amendment)
    event(db, case, user, "AMENDMENT_LINKED",
          f"Amendment {document.filename} row {source.row_no + 1}: {reason}")
    db.flush()
    audit.record(db, user, "amendment.link", "amendment", amendment.id,
                 target_trade_id=target.id, source_trade_id=source.id,
                 target_revision=target.revision, source_revision=source.revision,
                 document_id=document.id, sha256=document.sha256)
    db.commit()
    return amendment


def _check_evidence(db: Session, approval: Approval) -> str | None:
    evidence = approval.payload.get("_evidence", {})
    if evidence.get("result_id") != db.get(Case, approval.case_id).result_id:
        return "reconciliation result changed"
    batch = db.get(reconciliation.Batch, evidence.get("batch_id"))
    if not batch or batch.rule_version != evidence.get("rule_version"):
        return "reconciliation rule evidence changed"
    active = db.scalar(select(RuleSet).order_by(RuleSet.version.desc()).limit(1))
    if active and active.version != evidence.get("rule_version"):
        return "active reconciliation rules changed"
    investigation = db.scalar(select(AiAnalysis).where(AiAnalysis.case_id == approval.case_id)
                              .order_by(AiAnalysis.created_at.desc()).limit(1))
    expected_investigation = evidence.get("investigation")
    if expected_investigation:
        if (not investigation or investigation.id != expected_investigation["id"] or
                _json_hash({"output": investigation.output, "sources": investigation.sources}) !=
                expected_investigation["hash"]):
            return "investigation evidence changed"
    elif investigation:
        return "new investigation evidence was added"
    for trade_id, expected in evidence.get("trades", {}).items():
        trade = db.get(Trade, trade_id)
        if (not trade or (trade.revision or 1) != expected.get("revision") or
                trade.document_id != expected.get("document_id") or
                trade.document.sha256 != expected.get("sha256") or
                _values_hash(trade) != expected.get("values_hash") or
                trade.excluded != expected.get("excluded")):
            return f"trade evidence changed: {trade_id}"
    for document_id, digest in evidence.get("documents", {}).items():
        doc = db.get(Document, document_id)
        if not doc or doc.sha256 != digest:
            return f"document evidence changed: {document_id}"
    amendment = evidence.get("amendment")
    if amendment:
        record = db.get(Amendment, amendment["id"])
        source = db.get(Trade, record.source_trade_id) if record else None
        if (not source or (source.revision or 1) != amendment["source_revision"] or
                _values_hash(source) != amendment["snapshot_hash"]):
            return "amendment evidence changed"
        if source.document.sha256 != record.evidence_snapshot["document_sha256"]:
            return "amendment source document changed"
    return None


def decide(db: Session, user: User, approval_id: str, approve: bool, comment: str) -> Approval:
    approval = db.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
    if not approval:
        raise not_found("Approval request")
    if approval.status != "PENDING":
        raise conflict("This request has already been decided")
    if approval.requested_by == user.id:
        raise forbidden("You cannot approve or reject your own request (maker-checker)")
    case = get_case(db, approval.case_id, lock=True)
    if approve:
        stale_reason = _check_evidence(db, approval)
        if stale_reason:
            approval.status, approval.decided_by, approval.decided_at = "STALE", user.id, now()
            approval.decision_comment = f"Stale evidence: {stale_reason}"
            if case.status == "PENDING_APPROVAL":
                case.status = "IN_PROGRESS"
            event(db, case, user, "APPROVAL_STALE", stale_reason)
            audit.record(db, user, "approval.stale", "approval", approval.id,
                         reason=stale_reason, evidence=approval.payload.get("_evidence"))
            db.commit()
            raise conflict(f"Approval is stale ({stale_reason}); submit a fresh request")
    approval.decided_by, approval.decided_at = user.id, now()
    approval.decision_comment = comment
    approval.status = "APPROVED" if approve else "REJECTED"
    if approve:
        if approval.kind == "AMEND_TRADE":
            trade = trades.get_locked(db, approval.payload["trade_id"])
            trades.apply_changes(db, trade, approval.payload["changes"], approval.reason,
                                 db.get(User, approval.requested_by), "AMENDMENT")
        elif approval.kind == "AMEND_CONFIRMATION":
            amendment = db.get(Amendment, approval.payload["amendment_id"])
            trade = trades.get_locked(db, amendment.target_trade_id)
            trades.apply_changes(db, trade, amendment.evidence_snapshot["values"],
                                 amendment.reason, db.get(User, approval.requested_by),
                                 "AMENDMENT")
            amendment.status = "APPROVED"
            event(db, case, user, "AMENDMENT_APPROVED",
                  f"Applied broker document {amendment.document_id}; reverification required")
        elif approval.kind == "EXCLUDE_TRADE":
            trade = trades.get_locked(db, approval.payload["trade_id"])
            trade.excluded = True
            trade.revision = (trade.revision or 1) + 1
            case.status = "EXCLUDED"
        if approval.kind in ("AMEND_TRADE", "AMEND_CONFIRMATION"):
            case.status = "REVERIFICATION_PENDING"
            case.approved_action_id = approval.id
            case.reverification = {**(case.reverification or {}), "state": case.status,
                                   "approval_id": approval.id, "approved_at": now().isoformat(),
                                   "approval_reason": approval.reason,
                                   "decision_comment": comment,
                                   "evidence": approval.payload.get("_evidence")}
        if approval.kind == "ACCEPT_EXCEPTION":
            case.status = "ACCEPTED_UNRESOLVED"
            case.resolution_notes = f"{approval.reason}\nApproval: {comment}"
    else:
        case.status = "IN_PROGRESS"
    event(db, case, user, approval.status, comment)
    audit.record(db, user, f"approval.{approval.status.lower()}", "approval", approval.id,
                 comment=comment, kind=approval.kind)
    db.commit()
    return approval


def reverify(db: Session, user: User, case_id: str) -> Case:
    case = get_case(db, case_id, lock=True)
    if case.status not in ("REVERIFICATION_PENDING", "REVERIFICATION_FAILED"):
        raise conflict("Only an approved corrective action can be reverified")
    result = case.result
    bank = trades.get_locked(db, result.bank_trade_id) if result.bank_trade_id else None
    broker = trades.get_locked(db, result.broker_trade_id) if result.broker_trade_id else None
    rules = reconciliation.active_rules(db)
    previous = case.reverification or {}
    current_versions = {t.id: t.revision for t in (bank, broker) if t}
    if (case.status == "REVERIFICATION_FAILED" and
            previous.get("trade_versions") == current_versions and
            previous.get("rule_version") == rules.version):
        # A retried HTTP request after the completed failure is an idempotent replay.
        return case
    config = RuleConfig.model_validate(rules.config)
    evaluated = (matching.reconcile([reconciliation._record(broker)] if broker else [],
                                    [reconciliation._record(bank)] if bank else [], config)[0])
    blockers = []
    if not bank or not broker:
        blockers.append("Both current internal and broker records are required")
    if bank and (bank.excluded or bank.validation_status != "VALID"):
        blockers.append("Internal record is excluded or requires review")
    if broker and (broker.excluded or broker.validation_status != "VALID"):
        blockers.append("Broker confirmation is excluded or requires review")
    if evaluated.status != matching.MATCHED:
        blockers.append(evaluated.explanation)
    # Phase 16: when SSI or settlement calendar reference data exists for this trade,
    # missing/expired/conflicting SSI or holiday conflicts block resolution even at 0 exposure.
    from . import risk, settlement
    settlement_check = None
    if settlement.has_settlement_context(db, result):
        settlement_check = settlement.assess_result(db, result.id, persist=False)
        if settlement_check["readiness_status"] == "BLOCKED":
            blockers.extend(settlement_check["blocking_reasons"])
    passed = not blockers
    exposure = evaluated.exposure
    verification = {
        "state": "RECONCILED" if passed else "REVERIFICATION_FAILED",
        "at": now().isoformat(), "result_status": evaluated.status,
        "exposure": str(exposure) if exposure is not None else None,
        "exposure_currency": evaluated.exposure_currency,
        "differences": [{"field": d.field, "bank_value": d.bank_value,
                         "broker_value": d.broker_value,
                         "difference": str(d.difference) if d.difference is not None else None}
                        for d in evaluated.differences],
        "financial_flags": evaluated.financial_flags,
        "blocking_conditions": blockers,
        "rule_version": rules.version,
        "result_id": result.id,
        "trade_versions": {t.id: t.revision for t in (bank, broker) if t},
        "document_versions": {t.document_id: t.document.sha256 for t in (bank, broker) if t},
        "approved_action_id": case.approved_action_id,
        "settlement_readiness": settlement_check["readiness_status"] if settlement_check else None,
        "settlement_blocking_reasons": settlement_check["blocking_reasons"] if settlement_check else [],
    }
    old = case.reverification or {}
    history = [*old.get("history", []), {k: v for k, v in verification.items()}]
    case.reverification = {**old, **verification, "history": history}
    case.status = "RESOLVED" if passed else "REVERIFICATION_FAILED"
    if passed:
        case.resolution_notes = f"Deterministic reverification passed under rule version {rules.version}."
    event(db, case, user, "REVERIFIED" if passed else "REVERIFICATION_FAILED",
          f"{evaluated.status}; exposure {exposure} {evaluated.exposure_currency or ''}; "
          + ("all mandatory checks passed" if passed else "; ".join(blockers)))
    audit.record(db, user, "exception.reverify", "exception", case.id,
                 result=verification, original_exposure=str(result.exposure),
                 rule_version=rules.version)
    db.commit()
    if settlement_check:
        try:
            settlement.assess_result(db, result.id, user=user, persist=True)
            risk.assess_result(db, result.id, user=user, persist=True)
        except Exception:
            db.rollback()
    return case


def create_ticket(db: Session, user: User, case_id: str, description: str | None,
                  assignee_id: str | None, due: date | None) -> Ticket:
    case = get_case(db, case_id, lock=True)
    result = case.result
    existing = db.scalar(select(Ticket).where(Ticket.case_id == case.id, Ticket.status != "CLOSED"))
    if existing:
        raise conflict(f"Ticket TKT-{existing.number:05d} is already open for this exception",
                       details={"ticket_id": existing.id})
    assignee = _assignable(db, assignee_id) if assignee_id else None
    db.execute(text("SELECT pg_advisory_xact_lock(727001)"))  # gapless numbering
    number = (db.scalar(select(func.max(Ticket.number))) or 0) + 1
    priority = result.priority or "MEDIUM"
    fields = ", ".join(d["field"] for d in result.differences)
    ticket = Ticket(
        number=number, case_id=case.id, trade_ref=result.trade_ref,
        category=result.status + (f" ({fields})" if fields else "")[:30],
        description=description or f"{result.explanation}\n{result.suggested_action}",
        priority=priority, assignee_id=assignee.id if assignee else case.assignee_id,
        status="ASSIGNED" if (assignee or case.assignee_id) else "OPEN",
        due_date=due or date.today() + timedelta(days=DUE_DAYS[priority]), created_by=user.id)
    db.add(ticket)
    event(db, case, user, "TICKET", f"Ticket TKT-{number:05d} created")
    db.flush()
    audit.record(db, user, "ticket.create", "ticket", ticket.id, number=number)
    db.commit()
    return ticket


def update_ticket(db: Session, user: User, ticket_id: str, changes: dict) -> Ticket:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
    if not ticket:
        raise not_found("Ticket")
    if ticket.status == "CLOSED":
        raise conflict("Closed tickets cannot be changed")
    case = get_case(db, ticket.case_id)
    status = changes.get("status")
    if status:
        if status not in CASE_STATUSES:
            raise invalid(f"status must be one of {CASE_STATUSES}")
        if status in CLOSED and case.status not in CLOSED:
            raise conflict("Resolve the exception (with approval where required) before closing "
                           "its ticket", "APPROVAL_REQUIRED")
        ticket.status = status
    if changes.get("assignee_id"):
        ticket.assignee_id = _assignable(db, changes["assignee_id"]).id
        if ticket.status == "OPEN":
            ticket.status = "ASSIGNED"
    if changes.get("due_date"):
        ticket.due_date = changes["due_date"]
    if changes.get("resolution_notes") is not None:
        ticket.resolution_notes = changes["resolution_notes"]
    summary = ", ".join(f"{k}={v}" for k, v in changes.items() if v is not None)
    event(db, case, user, "TICKET", f"TKT-{ticket.number:05d} updated: {summary}")
    audit.record(db, user, "ticket.update", "ticket", ticket.id,
                 changes={k: str(v) for k, v in changes.items() if v is not None})
    db.commit()
    return ticket
