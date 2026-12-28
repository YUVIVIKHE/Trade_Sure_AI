from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import not_found
from ..models import (AiAnalysis, Amendment, Approval, AuditLog, Batch, Case, Document,
                      Result, Trade, User, WorkflowEvent)
from ..services.activity import event_dict
from .deps import current_user
from .serialize import row

router = APIRouter(tags=["Workflow activity"])


@router.get("/activity")
def activity(case_id: str | None = None, document_id: str | None = None,
             batch_id: str | None = None, limit: int = Query(50, ge=1, le=200),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .deps import permissions_of
    permissions = permissions_of(db, user)
    if case_id and "exceptions:read" not in permissions:
        from ..core.errors import forbidden
        raise forbidden()
    if document_id and "documents:read" not in permissions:
        from ..core.errors import forbidden
        raise forbidden()
    if batch_id and "exceptions:read" not in permissions:
        from ..core.errors import forbidden
        raise forbidden()
    query = select(WorkflowEvent)
    if case_id:
        query = query.where(WorkflowEvent.case_id == case_id)
    elif document_id:
        query = query.where(WorkflowEvent.document_id == document_id)
    elif batch_id:
        query = query.where(WorkflowEvent.batch_id == batch_id)
    elif "audit:read" not in permissions:
        # Non-auditors see events they personally initiated, or events on visible cases.
        visible = []
        if "exceptions:read" in permissions:
            visible.append(WorkflowEvent.case_id.is_not(None))
            visible.append(WorkflowEvent.batch_id.is_not(None))
        if "documents:read" in permissions:
            visible.append(WorkflowEvent.document_id.is_not(None))
        from sqlalchemy import or_
        query = query.where(or_(WorkflowEvent.actor_id == user.id, *visible)) if visible else query.where(
            WorkflowEvent.actor_id == user.id)
    events = db.scalars(query.order_by(WorkflowEvent.at.desc(), WorkflowEvent.id.desc()).limit(limit)).all()
    people = {p.id: p.full_name for p in db.scalars(select(User).where(
        User.id.in_([e.actor_id for e in events if e.actor_id])))}
    return {"items": [event_dict(e, people.get(e.actor_id)) for e in reversed(events)]}


def stage(number: int, name: str, state: str, source: str, action: str | None = None) -> dict:
    return {"number": number, "name": name, "status": state, "source": source,
            "next_action": action}


@router.get("/workflow/results/{result_id}/lifecycle")
def lifecycle(result_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ..core.errors import forbidden
    from .deps import permissions_of
    if "exceptions:read" not in permissions_of(db, user):
        raise forbidden()
    result = db.get(Result, result_id)
    if not result:
        raise not_found("Reconciliation result")
    batch = db.get(Batch, result.batch_id)
    docs = [db.get(Document, t.document_id) for t in (
        db.get(Trade, result.bank_trade_id) if result.bank_trade_id else None,
        db.get(Trade, result.broker_trade_id) if result.broker_trade_id else None) if t]
    case = db.scalar(select(Case).where(Case.result_id == result.id))
    status = result.status
    docs_ready = bool(docs) and all(d.status == "EXTRACTED" for d in docs)
    review_needed = any(t.validation_status != "VALID" for t in (
        db.get(Trade, result.bank_trade_id) if result.bank_trade_id else None,
        db.get(Trade, result.broker_trade_id) if result.broker_trade_id else None) if t)
    approvals = list(db.scalars(select(Approval).where(Approval.case_id == case.id)
                                .order_by(Approval.requested_at)) if case else [])
    amendments = list(db.scalars(select(Amendment).where(Amendment.case_id == case.id)
                                 .order_by(Amendment.created_at)) if case else [])
    analyses = list(db.scalars(select(AiAnalysis).where(AiAnalysis.case_id == case.id)
                               .order_by(AiAnalysis.created_at)) if case else [])
    completed = batch.status == "COMPLETED"
    clean = status == "MATCHED"
    pending_approval = any(a.status == "PENDING" for a in approvals)
    latest_approval = approvals[-1] if approvals else None
    corrective_approval = latest_approval and latest_approval.kind in ("AMEND_TRADE", "AMEND_CONFIRMATION")
    noncorrective_approval = latest_approval and latest_approval.status == "APPROVED" and not corrective_approval
    verified = bool(case and (case.reverification or {}).get("state") == "RECONCILED")
    failed_reverify = bool(case and (case.reverification or {}).get("state") == "REVERIFICATION_FAILED")
    from ..services import settlement as settlement_svc
    settle_row = settlement_svc.latest_assessment(db, result.id)
    settle_blocked = bool(result.financial_flags) or bool(settle_row and settle_row.readiness_status == "BLOCKED")
    settle_state = "BLOCKED" if settle_blocked else "DONE" if (settle_row or completed) else "PENDING"
    settle_action = ("Resolve settlement readiness blockers" if (settle_row and settle_row.readiness_status == "BLOCKED") else None)
    stages = [
        stage(1, "Dashboard / case initialization", "DONE" if completed else "PENDING", "batch and result records"),
        stage(2, "Document Upload", "DONE" if docs else "PENDING", "source documents"),
        stage(3, "Document Processing", "DONE" if docs_ready else "WAITING_INPUT" if any(d.status == "NEEDS_CLASSIFICATION" for d in docs) else "BLOCKED" if any(d.status == "FAILED" for d in docs) else "RUNNING" if any(d.status == "PROCESSING" for d in docs) else "PENDING", "document status and processing jobs"),
        stage(4, "Data Extraction", "DONE" if docs_ready else "WAITING_INPUT" if any(d.status == "NEEDS_CLASSIFICATION" for d in docs) else "BLOCKED" if any(d.status == "FAILED" for d in docs) else "PENDING", "stored trade rows"),
        stage(5, "Extraction Review", "WAITING_INPUT" if review_needed else "DONE" if docs_ready else "PENDING", "trade validation status", "Review flagged rows" if review_needed else None),
        stage(6, "OMS / Internal Record Selection", "DONE" if result.bank_trade_id else "BLOCKED" if completed else "PENDING", "reconciliation result internal record reference", "Resolve ambiguous internal record" if not result.bank_trade_id and not clean else None),
        stage(7, "Trade Matching", "DONE" if completed else "RUNNING" if batch.status == "RUNNING" else "PENDING", "deterministic reconciliation result"),
        stage(8, "Discrepancy Detection", "DONE" if completed else "PENDING", "result status and differences"),
        stage(9, "Settlement Validation", settle_state, "settlement readiness assessments, SSI versions, calendars and financial flags", settle_action),
        stage(10, "Exception Creation", "SKIPPED" if clean else "DONE" if case else "PENDING", "case exists only for non-matched results"),
        stage(11, "AI Investigation", "SKIPPED" if clean else "DONE" if analyses else "PENDING", "persisted AI analysis", "Run investigation" if case and not analyses else None),
        stage(12, "Supervisor Approval", "SKIPPED" if clean else "WAITING" if pending_approval else "DONE" if any(a.status == "APPROVED" for a in approvals) else "PENDING", "approval request history", "Independent supervisor decision" if pending_approval else None),
        stage(13, "Amended Confirmation", "SKIPPED" if clean or noncorrective_approval or (latest_approval and latest_approval.kind == "AMEND_TRADE") else "DONE" if amendments else "PENDING", "linked amendment evidence"),
        stage(14, "Reverification", "SKIPPED" if clean or noncorrective_approval else "DONE" if verified else "BLOCKED" if failed_reverify else "PENDING", "mandatory deterministic reverification"),
        stage(15, "Final Reconciliation Output", "DONE" if clean or verified else "BLOCKED" if case and case.status == "ACCEPTED_UNRESOLVED" else "PENDING", "matching result or reverification outcome"),
    ]
    responsible = ("TRADE_OPERATIONS" if review_needed else "RECONCILIATION_SPECIALIST" if not completed or not result.bank_trade_id else "SUPERVISOR" if pending_approval else "EXCEPTION_INVESTIGATOR" if case and not verified else "AUDITOR")
    return {"result": {"id": result.id, "trade_ref": result.trade_ref, "status": result.status,
                       "case_id": case.id if case else None, "case_status": case.status if case else None,
                       "exposure": str(result.exposure) if result.exposure is not None else None,
                       "currency": result.exposure_currency, "differences": result.differences,
                       "financial_flags": result.financial_flags,
                       "reverification": case.reverification if case else None},
            "responsible_role": responsible, "stages": stages,
            "documents": [{"id": d.id, "filename": d.filename, "status": d.status} for d in docs],
            "approval_state": approvals[-1].status if approvals else None,
            "amendment_version": len(amendments), "reverification_outcome": (case.reverification or {}).get("state") if case else None}


@router.get("/dashboard/work-queue")
def work_queue(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from sqlalchemy import func
    from ..core.errors import forbidden
    from .deps import permissions_of
    from ..models import Trade
    permissions = permissions_of(db, user)
    role = user.active_role
    if not role:
        raise forbidden("Select an authorized workspace to view its work queue")
    def count(query): return db.scalar(query) or 0
    metrics = {}
    if role == "TRADE_OPERATIONS":
        metrics = {"new_documents": count(select(func.count()).select_from(Document).where(Document.status == "QUEUED")),
                   "failed_processing": count(select(func.count()).select_from(Document).where(Document.status == "FAILED")),
                   "pending_extraction_review": count(select(func.count()).select_from(Trade).where(Trade.validation_status != "VALID", Trade.excluded.is_(False)))}
    elif role == "RECONCILIATION_SPECIALIST":
        latest = db.scalar(select(Batch.id).where(Batch.status == "COMPLETED")
                           .order_by(Batch.created_at.desc()).limit(1))
        metrics = {"unmatched_or_ambiguous": count(select(func.count()).select_from(Result).where(
                       Result.batch_id == latest, Result.status != "MATCHED")) if latest else 0,
                   "pending_batches": count(select(func.count()).select_from(Batch).where(Batch.status.in_(("QUEUED", "RUNNING"))))}
    elif role == "EXCEPTION_INVESTIGATOR":
        metrics = {"open_cases": count(select(func.count()).select_from(Case).where(Case.status.in_(("OPEN", "ASSIGNED", "IN_PROGRESS", "PENDING_BROKER")))),
                   "pending_approvals": count(select(func.count()).select_from(Approval).where(Approval.status == "PENDING"))}
    elif role == "SUPERVISOR":
        metrics = {"pending_approvals": count(select(func.count()).select_from(Approval).where(Approval.status == "PENDING")),
                   "stale_or_rejected": count(select(func.count()).select_from(Approval).where(Approval.status.in_(("STALE", "REJECTED"))))}
    elif role == "AUDITOR":
        metrics = {"historical_results": count(select(func.count()).select_from(Result)),
                   "approval_history": count(select(func.count()).select_from(Approval)),
                   "audit_entries": count(select(func.count()).select_from(AuditLog))}
    elif role == "ADMIN":
        metrics = {"users": count(select(func.count()).select_from(User)),
                   "documents": count(select(func.count()).select_from(Document))}
    return {"role": role, "metrics": metrics}
