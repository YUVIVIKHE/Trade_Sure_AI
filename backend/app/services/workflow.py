"""Exception lifecycle, maker-checker approvals and tickets."""
from datetime import date, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.errors import conflict, forbidden, invalid, not_found
from ..models import Approval, Case, CaseEvent, Ticket, User, now
from . import audit, trades

CASE_STATUSES = ("OPEN", "ASSIGNED", "IN_PROGRESS", "PENDING_BROKER", "PENDING_APPROVAL",
                 "RESOLVED", "CLOSED")
CLOSED = ("RESOLVED", "CLOSED")
APPROVAL_KINDS = ("ACCEPT_EXCEPTION", "AMEND_TRADE", "EXCLUDE_TRADE")
DUE_DAYS = {"HIGH": 1, "MEDIUM": 3, "LOW": 5}  # demonstration settings


def get_case(db: Session, case_id: str, lock: bool = False) -> Case:
    query = select(Case).where(Case.id == case_id)
    case = db.scalar(query.with_for_update() if lock else query)
    if not case:
        raise not_found("Exception")
    return case


def event(db: Session, case: Case, user: User | None, kind: str, message: str) -> None:
    db.add(CaseEvent(case_id=case.id, user_id=user.id if user else None, kind=kind,
                     message=message))


def _assignable(db: Session, user_id: str) -> User:
    person = db.get(User, user_id)
    if not person or not person.is_active or person.role not in ("ADMIN", "OPERATIONS"):
        raise invalid("Work can only be assigned to active operations or admin users")
    return person


def _editable(case: Case) -> None:
    if case.status == "PENDING_APPROVAL":
        raise conflict("This exception is waiting for approval")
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
    """Direct resolution is only for low-priority items; the rest need a second person."""
    case = get_case(db, case_id, lock=True)
    _editable(case)
    if case.status == "RESOLVED":
        raise conflict("Already resolved")
    if case.result.priority in ("HIGH", "MEDIUM"):
        raise conflict(f"{case.result.priority.title()}-priority exceptions need approval. "
                       "Submit an approval request.", "APPROVAL_REQUIRED")
    case.status, case.resolution_notes = "RESOLVED", notes
    event(db, case, user, "RESOLVED", notes)
    audit.record(db, user, "exception.resolve", "exception", case.id, notes=notes)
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
    if kind != "ACCEPT_EXCEPTION":
        linked = {result.bank_trade_id, result.broker_trade_id, *result.related_trade_ids}
        if payload.get("trade_id") not in linked:
            raise invalid("trade_id must be one of the records behind this exception")
        if kind == "AMEND_TRADE":
            trades.validate_changes(db, trades.get_locked(db, payload["trade_id"]),
                                    payload.get("changes"))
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


def decide(db: Session, user: User, approval_id: str, approve: bool, comment: str) -> Approval:
    approval = db.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
    if not approval:
        raise not_found("Approval request")
    if approval.status != "PENDING":
        raise conflict("This request has already been decided")
    if approval.requested_by == user.id:
        raise forbidden("You cannot approve or reject your own request (maker-checker)")
    case = get_case(db, approval.case_id, lock=True)
    approval.decided_by, approval.decided_at = user.id, now()
    approval.decision_comment = comment
    approval.status = "APPROVED" if approve else "REJECTED"
    if approve:
        if approval.kind == "AMEND_TRADE":
            trade = trades.get_locked(db, approval.payload["trade_id"])
            trades.apply_changes(db, trade, approval.payload["changes"], approval.reason,
                                 db.get(User, approval.requested_by), "AMENDMENT")
        elif approval.kind == "EXCLUDE_TRADE":
            trades.get_locked(db, approval.payload["trade_id"]).excluded = True
        case.status, case.resolution_notes = "RESOLVED", f"{approval.reason}\nApproval: {comment}"
    else:
        case.status = "IN_PROGRESS"
    event(db, case, user, approval.status, comment)
    audit.record(db, user, f"approval.{approval.status.lower()}", "approval", approval.id,
                 comment=comment, kind=approval.kind)
    db.commit()
    return approval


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
