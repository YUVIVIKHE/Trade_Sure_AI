from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Header, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import invalid, not_found
from ..models import (AiAnalysis, AgentExecution, Approval, Attachment, Case, CaseEvent, EmailDraft, InvestigationRun, Result,
                      Ticket, User, uid)
from ..schemas import (AmendmentCreate, ApprovalCreate, Assign, CaseRef, CaseUpdate, Decision, EmailGenerate,
                       EmailUpdate, Resolve, SendConfirm, TicketCreate, TicketUpdate)
from ..services import ai, audit, emails, workflow
from ..services import agent_investigation
from ..services.documents import safe_filename
from ..services.storage import storage
from .deps import Page, require
from .serialize import names, row

router = APIRouter(tags=["Exceptions and workflow"])
read = require("exceptions:read")


def case_dict(case: Case, people: dict) -> dict:
    r = case.result
    return {**row(case), "assignee_name": people.get(case.assignee_id), "batch_id": r.batch_id,
            **{k: v for k, v in row(r).items() if k in (
                "trade_ref", "stock", "priority", "risk_score", "exposure", "exposure_currency",
                "explanation", "suggested_action", "counterparty", "trade_date")},
            "result_status": r.status,
            "mismatched_fields": [d["field"] for d in r.differences]}


@router.get("/exceptions")
def exceptions(batch_id: str | None = None, status: str | None = None, priority: str | None = None,
               result_status: str | None = None, mine: bool = False, search: str = "",
               page: Page = Depends(), user=Depends(read), db: Session = Depends(get_db)):
    query = select(Case).join(Result).order_by(Result.risk_score.desc(), Case.updated_at.desc())
    for value, column in ((batch_id, Result.batch_id), (status, Case.status),
                          (priority, Result.priority), (result_status, Result.status)):
        if value:
            query = query.where(column == value)
    if mine:
        query = query.where(Case.assignee_id == user.id)
    if search:
        query = query.where(Result.trade_ref.icontains(search, autoescape=True))
    people = names(db)
    return page.of(db, query, lambda c: case_dict(c, people))


@router.get("/exceptions/{case_id}")
def exception(case_id: str, user=Depends(read), db: Session = Depends(get_db)):
    case = workflow.get_case(db, case_id)
    people = names(db)

    def children(model, order):
        return db.scalars(select(model).where(model.case_id == case_id).order_by(order)).all()

    return {
        **case_dict(case, people),
        "result": row(case.result),
        "events": [{**row(e), "user_name": people.get(e.user_id)}
                   for e in children(CaseEvent, CaseEvent.at)],
        "tickets": [row(t) for t in children(Ticket, Ticket.created_at)],
        "emails": [row(e) for e in children(EmailDraft, EmailDraft.updated_at.desc())],
        "approvals": [_approval(a, people) for a in children(Approval, Approval.requested_at.desc())],
        "amendments": [row(a) for a in children(workflow.Amendment, workflow.Amendment.created_at)],
        "reverification": case.reverification,
        "analyses": [row(a) for a in children(AiAnalysis, AiAnalysis.created_at.desc())],
        "investigations": [agent_investigation.serialize_run(db, run) for run in
                           children(InvestigationRun, InvestigationRun.created_at.desc())],
        "ai_available": ai.available(),
    }


@router.patch("/exceptions/{case_id}")
def update(case_id: str, body: CaseUpdate, user=Depends(require("exceptions:write")),
           db: Session = Depends(get_db)):
    return row(workflow.update_case(db, user, case_id, body.status, body.note))


@router.post("/exceptions/{case_id}/assign")
def assign(case_id: str, body: Assign, user=Depends(require("exceptions:assign")),
           db: Session = Depends(get_db)):
    return row(workflow.assign(db, user, case_id, body.assignee_id))


@router.post("/exceptions/{case_id}/resolve")
def resolve(case_id: str, body: Resolve, user=Depends(require("exceptions:write")),
            db: Session = Depends(get_db)):
    return row(workflow.resolve(db, user, case_id, body.notes))


# --- approvals ---
def _approval(a: Approval, people: dict) -> dict:
    return {**row(a), "requested_by_name": people.get(a.requested_by),
            "decided_by_name": people.get(a.decided_by)}


@router.get("/approvals")
def approvals(status: str | None = None, page: Page = Depends(), user=Depends(read),
              db: Session = Depends(get_db)):
    query = select(Approval).order_by(Approval.requested_at.desc())
    if status:
        query = query.where(Approval.status == status)
    people = names(db)

    def item(a):
        r = db.get(Case, a.case_id).result
        return {**_approval(a, people), "trade_ref": r.trade_ref, "priority": r.priority}

    return page.of(db, query, item)


@router.post("/approvals", status_code=201)
def request_approval(body: ApprovalCreate, user=Depends(require("approvals:request")),
                     db: Session = Depends(get_db)):
    return row(workflow.request_approval(db, user, body.case_id, body.kind, body.payload, body.reason))


@router.post("/exceptions/{case_id}/amendments", status_code=201)
def link_amendment(case_id: str, body: AmendmentCreate,
                   user=Depends(require("documents:write")), db: Session = Depends(get_db)):
    return row(workflow.link_amendment(db, user, case_id, body.document_id,
                                       body.source_trade_id, body.reason))


@router.post("/exceptions/{case_id}/reverify")
def reverify(case_id: str, user=Depends(require("recon:run")), db: Session = Depends(get_db)):
    return row(workflow.reverify(db, user, case_id))


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: str, body: Decision, user=Depends(require("approvals:decide")),
            db: Session = Depends(get_db)):
    return row(workflow.decide(db, user, approval_id, True, body.comment))


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: str, body: Decision, user=Depends(require("approvals:decide")),
           db: Session = Depends(get_db)):
    return row(workflow.decide(db, user, approval_id, False, body.comment))


# --- tickets ---
def _ticket(t: Ticket, people: dict) -> dict:
    return {**row(t), "code": f"TKT-{t.number:05d}", "assignee_name": people.get(t.assignee_id)}


def _find_ticket(db: Session, ticket_id: str) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise not_found("Ticket")
    return ticket


@router.get("/tickets")
def tickets(status: str | None = None, search: str = "", page: Page = Depends(),
            user=Depends(read), db: Session = Depends(get_db)):
    query = select(Ticket).order_by(Ticket.number.desc())
    if status:
        query = query.where(Ticket.status == status)
    if search:
        query = query.where(Ticket.trade_ref.icontains(search, autoescape=True))
    people = names(db)
    return page.of(db, query, lambda t: _ticket(t, people))


@router.get("/tickets/{ticket_id}")
def ticket(ticket_id: str, user=Depends(read), db: Session = Depends(get_db)):
    found = _find_ticket(db, ticket_id)
    people = names(db)
    files = db.scalars(select(Attachment).where(Attachment.ticket_id == ticket_id)).all()
    history = db.scalars(select(CaseEvent).where(CaseEvent.case_id == found.case_id)
                         .order_by(CaseEvent.at)).all()
    return {**_ticket(found, people),
            "attachments": [row(a, "storage_key") for a in files],
            "events": [{**row(e), "user_name": people.get(e.user_id)} for e in history]}


@router.post("/tickets", status_code=201)
def create_ticket(body: TicketCreate, user=Depends(require("tickets:write")),
                  db: Session = Depends(get_db)):
    t = workflow.create_ticket(db, user, body.case_id, body.description, body.assignee_id,
                               body.due_date)
    return _ticket(t, names(db))


@router.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: str, body: TicketUpdate, user=Depends(require("tickets:write")),
                  db: Session = Depends(get_db)):
    t = workflow.update_ticket(db, user, ticket_id, body.model_dump(exclude_none=True))
    return _ticket(t, names(db))


ATTACHMENT_TYPES = ("pdf", "png", "jpg", "jpeg", "txt", "csv", "xlsx", "xls", "docx", "eml")


@router.post("/tickets/{ticket_id}/attachments", status_code=201)
def attach(ticket_id: str, file: UploadFile = File(...), user=Depends(require("tickets:write")),
           db: Session = Depends(get_db)):
    ticket = _find_ticket(db, ticket_id)
    name = safe_filename(file.filename)
    extension = name.rsplit(".", 1)[-1].lower()
    data = file.file.read(10 * 1024 * 1024 + 1)
    if extension not in ATTACHMENT_TYPES or not data or len(data) > 10 * 1024 * 1024:
        raise invalid(f"Attach a non-empty file up to 10 MB of type {', '.join(ATTACHMENT_TYPES)}")
    item = Attachment(id=uid(), ticket_id=ticket.id, filename=name, size=len(data),
                      uploaded_by=user.id)
    item.storage_key = f"attachments/{item.id}.{extension}"
    storage().put(item.storage_key, data)
    db.add(item)
    audit.record(db, user, "ticket.attach", "ticket", ticket.id, filename=name)
    db.commit()
    return row(item, "storage_key")


@router.get("/attachments/{attachment_id}")
def attachment(attachment_id: str, user=Depends(read), db: Session = Depends(get_db)):
    item = db.get(Attachment, attachment_id)
    if not item:
        raise not_found("Attachment")
    return Response(storage().get(item.storage_key), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.filename)}"})


# --- email drafts and AI ---
@router.get("/email-drafts")
def drafts(status: str | None = None, page: Page = Depends(), user=Depends(read),
           db: Session = Depends(get_db)):
    query = select(EmailDraft).order_by(EmailDraft.updated_at.desc())
    if status:
        query = query.where(EmailDraft.status == status)
    return page.of(db, query,
                   lambda e: {**row(e), "trade_ref": db.get(Case, e.case_id).result.trade_ref})


@router.post("/ai/generate-email", status_code=201)
def generate_email(body: EmailGenerate, user=Depends(require("emails:write")),
                   db: Session = Depends(get_db)):
    """Rule-based template by default; with use_ai, the latest AI clarification is the body."""
    text = None
    if body.use_ai:
        latest = db.scalar(select(AiAnalysis).where(AiAnalysis.case_id == body.case_id)
                           .order_by(AiAnalysis.created_at.desc()).limit(1))
        if not latest:
            raise invalid("Run an AI investigation first")
        text = latest.output["broker_clarification_request"]
    return row(emails.create(db, user, body.case_id, body=text))


@router.patch("/email-drafts/{draft_id}")
def edit_email(draft_id: str, body: EmailUpdate, user=Depends(require("emails:write")),
               db: Session = Depends(get_db)):
    return row(emails.update(db, user, draft_id, body.to_address, body.subject, body.body))


@router.post("/email-drafts/{draft_id}/send")
def send_email(draft_id: str, body: SendConfirm, user=Depends(require("emails:send")),
               db: Session = Depends(get_db)):
    return row(emails.send(db, user, draft_id))


@router.post("/ai/investigate", status_code=201)
def investigate(body: CaseRef, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                user=Depends(require("ai:use")), db: Session = Depends(get_db)):
    return row(ai.investigate(db, user, body.case_id, idempotency_key))


@router.get("/ai/investigations/{run_id}")
def get_investigation(run_id: str, user=Depends(read), db: Session = Depends(get_db)):
    run = db.get(InvestigationRun, run_id)
    if not run:
        raise not_found("Investigation")
    return agent_investigation.serialize_run(db, run)


@router.post("/ai/investigations/{run_id}/cancel")
def cancel_investigation(run_id: str, user=Depends(require("ai:use")), db: Session = Depends(get_db)):
    run = db.get(InvestigationRun, run_id)
    if not run:
        raise not_found("Investigation")
    return agent_investigation.serialize_run(db, agent_investigation.cancel_run(db, run, user))


@router.post("/ai/investigations/{run_id}/retry", status_code=201)
def retry_investigation(run_id: str, user=Depends(require("ai:use")), db: Session = Depends(get_db)):
    previous = db.get(InvestigationRun, run_id)
    if not previous:
        raise not_found("Investigation")
    if previous.status != "FAILED":
        raise invalid("Only a failed investigation can be retried")
    run, _ = agent_investigation.run_investigation(db, user, previous.case_id)
    return agent_investigation.serialize_run(db, run)


@router.get("/ai/provider-status")
def ai_provider_status(user=Depends(read)):
    """Safe non-secret status of configured AI provider, live agent mode, and embeddings."""
    return ai.provider_status()


@router.post("/ai/explain")
def explain(body: CaseRef, user=Depends(read), db: Session = Depends(get_db)):
    """The deterministic explanation; works whether or not AI is configured."""
    case = workflow.get_case(db, body.case_id)
    r = case.result
    return {"source": "rules", "explanation": r.explanation, "suggested_action": r.suggested_action,
            "differences": r.differences, "triggered_rules": r.triggered_rules,
            "ai_available": ai.available()}
