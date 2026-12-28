"""Phase 17 API: Broker inbox, drafts, maker-checker outbound delivery, and amendment correlation."""
from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.errors import invalid, not_found
from ..models import BrokerMessage, User
from ..schemas import (BrokerCorrelateRequest, BrokerDraftCreate, BrokerInboundSandbox,
                       BrokerMessageEdit, Decision, SendConfirm)
from ..services import broker_comms
from ..workers.celery_app import enqueue, send_broker_message_task
from .deps import Page, require
from .serialize import row

router = APIRouter(tags=["Broker communications"])


def _safe_msg(msg: BrokerMessage) -> dict:
    data = row(msg)
    # Never expose internal storage paths directly.
    data["attachments"] = [{k: v for k, v in att.items() if k != "storage_key"}
                           for att in (data.get("attachments") or [])]
    return data


@router.get("/broker-comms/status")
def email_status(user=Depends(require("exceptions:read"))):
    s = get_settings()
    return {
        "email_mode": s.email_mode,
        "smtp_configured": bool(s.smtp_host and s.smtp_from),
        "imap_configured": bool(s.imap_host and s.imap_username),
        "allowed_domains": [d.strip() for d in s.email_allowed_domains.split(",") if d.strip()],
        "max_attachment_mb": s.email_max_attachment_mb,
        "max_retries": s.email_max_retries,
    }


@router.get("/broker-comms/messages")
def list_messages(direction: str | None = None, status: str | None = None,
                  case_id: str | None = None, correlation_status: str | None = None,
                  page: Page = Depends(), user=Depends(require("exceptions:read")),
                  db: Session = Depends(get_db)):
    query = select(BrokerMessage).order_by(BrokerMessage.created_at.desc())
    if direction:
        query = query.where(BrokerMessage.direction == direction.upper())
    if status:
        query = query.where(BrokerMessage.status == status.upper())
    if case_id:
        query = query.where(BrokerMessage.case_id == case_id)
    if correlation_status:
        query = query.where(BrokerMessage.correlation_status == correlation_status.upper())
    return page.of(db, query, _safe_msg)


@router.get("/broker-comms/messages/{message_id}")
def get_message(message_id: str, user=Depends(require("exceptions:read")),
                db: Session = Depends(get_db)):
    msg = db.get(BrokerMessage, message_id)
    if not msg:
        raise not_found("Broker message")
    return _safe_msg(msg)


@router.post("/broker-comms/outbound/draft", status_code=201)
def create_draft(body: BrokerDraftCreate, user: User = Depends(require("emails:write")),
                 db: Session = Depends(get_db)):
    msg = broker_comms.create_draft(
        db, user, body.case_id, to_address=body.to_address,
        subject=body.subject, body=body.body, use_ai=body.use_ai,
    )
    return _safe_msg(msg)


@router.patch("/broker-comms/messages/{message_id}")
def edit_draft(message_id: str, body: BrokerMessageEdit,
               user: User = Depends(require("emails:write")), db: Session = Depends(get_db)):
    return _safe_msg(broker_comms.edit_draft(
        db, user, message_id, to_address=body.to_address, subject=body.subject, body=body.body))


@router.post("/broker-comms/messages/{message_id}/request-approval")
def request_approval(message_id: str, user: User = Depends(require("emails:write")),
                     db: Session = Depends(get_db)):
    return _safe_msg(broker_comms.request_approval(db, user, message_id))


@router.post("/broker-comms/messages/{message_id}/approve")
def approve_outbound(message_id: str, body: Decision,
                     user: User = Depends(require("approvals:decide")),
                     db: Session = Depends(get_db)):
    return _safe_msg(broker_comms.decide_approval(
        db, user, message_id, approve=True, comment=body.comment))


@router.post("/broker-comms/messages/{message_id}/reject")
def reject_outbound(message_id: str, body: Decision,
                    user: User = Depends(require("approvals:decide")),
                    db: Session = Depends(get_db)):
    return _safe_msg(broker_comms.decide_approval(
        db, user, message_id, approve=False, comment=body.comment))


@router.post("/broker-comms/messages/{message_id}/send")
def send_outbound(message_id: str, body: SendConfirm,
                  user: User = Depends(require("emails:send")), db: Session = Depends(get_db)):
    return _safe_msg(broker_comms.dispatch(db, message_id, actor=user))


@router.post("/broker-comms/messages/{message_id}/retry")
def retry_outbound(message_id: str, user: User = Depends(require("emails:send")),
                   db: Session = Depends(get_db)):
    msg = broker_comms.retry_outbound(db, user, message_id)
    if not enqueue(send_broker_message_task, msg.id):
        msg.status = "RETRY_PENDING"
        msg.last_error = "Queue unavailable"
        db.commit()
    db.refresh(msg)
    return _safe_msg(msg)


@router.post("/broker-comms/inbound/sandbox", status_code=201)
def receive_sandbox(body: BrokerInboundSandbox, user: User = Depends(require("emails:write")),
                    db: Session = Depends(get_db)):
    msg, duplicate = broker_comms.ingest_inbound(
        db, from_address=body.from_address, to_address=body.to_address,
        subject=body.subject, body=body.body, message_id=body.message_id,
        in_reply_to=body.in_reply_to,
        attachments=[a.model_dump() for a in body.attachments],
        channel="SANDBOX", actor=user,
    )
    out = _safe_msg(msg)
    out["duplicate"] = duplicate
    return out


@router.post("/broker-comms/inbound/eml", status_code=201)
def receive_eml(file: UploadFile = File(...), user: User = Depends(require("emails:write")),
                db: Session = Depends(get_db)):
    limit = get_settings().email_max_attachment_mb * 1024 * 1024
    raw = file.file.read(limit + 1)
    if not raw or len(raw) > limit:
        raise invalid(f"EML file must be non-empty and <= {get_settings().email_max_attachment_mb} MB")
    msg, duplicate = broker_comms.ingest_eml(db, raw, actor=user, channel="SANDBOX")
    out = _safe_msg(msg)
    out["duplicate"] = duplicate
    return out


@router.post("/broker-comms/inbound/poll")
def poll_imap(user: User = Depends(require("emails:write")), db: Session = Depends(get_db)):
    return broker_comms.poll_imap(db, actor=user)


@router.post("/broker-comms/messages/{message_id}/correlate")
def correlate(message_id: str, body: BrokerCorrelateRequest,
              user: User = Depends(require("emails:write")), db: Session = Depends(get_db)):
    return _safe_msg(broker_comms.correlate_manual(db, user, message_id, body.case_id, body.note))


@router.post("/broker-comms/messages/{message_id}/process-amendment")
def process_amendment(message_id: str, user: User = Depends(require("documents:write")),
                      db: Session = Depends(get_db)):
    return broker_comms.process_amendment_attachments(db, user, message_id)
