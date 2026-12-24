"""Drafts are generated from stored results. Nothing is sent without an explicit request."""
import logging
import smtplib
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, conflict, invalid, not_found
from ..models import Broker, Case, EmailDraft, User, now
from . import audit, workflow

log = logging.getLogger(__name__)
LABELS = {"trade_date": "Trade date", "settlement_date": "Settlement date", "side": "Buy/Sell",
          "isin": "ISIN", "quantity": "Quantity", "price": "Price", "currency": "Currency",
          "counterparty": "Counterparty"}


def template(case: Case) -> tuple[str, str]:
    r = case.result
    trade = r.broker_snapshot or r.bank_snapshot or {}
    broker = r.counterparty or "Team"
    lines = [f"Dear {broker},", "",
             f"We are reconciling trade {r.trade_ref}"
             + (f" ({r.stock}, ISIN {trade.get('isin')}, trade date {trade.get('trade_date')})"
                if trade else "") + ".", ""]
    if r.status == "MISSING_FROM_BROKER":
        lines += [f"We have booked this trade ({trade.get('side')} {trade.get('quantity')} at "
                  f"{trade.get('price')} {trade.get('currency')}) but have not received your "
                  "confirmation.", "Please send the confirmation."]
    elif r.status == "MISSING_IN_BANK":
        lines += [f"Your confirmation reports {trade.get('side')} {trade.get('quantity')} at "
                  f"{trade.get('price')} {trade.get('currency')}, which we cannot match to our "
                  "records.", "Please send the order details and execution evidence."]
    elif r.status == "DUPLICATE":
        lines += ["We received this trade more than once.",
                  "Please confirm that only one trade was executed."]
    else:
        lines += ["We found the following differences:"]
        lines += [f"- {LABELS[d['field']]}: our record {d['bank_value']}; your confirmation "
                  f"{d['broker_value']}" for d in r.differences]
        if not r.differences:
            lines += [f"- {r.explanation}"]
        lines += ["", "Please check your execution records and either confirm our values or send "
                      "an amended confirmation with supporting details."]
    lines += ["", "Regards,", "Trade Operations"]
    return f"Trade {r.trade_ref}: clarification required", "\n".join(lines)


def create(db: Session, user: User, case_id: str, subject: str | None = None,
           body: str | None = None) -> EmailDraft:
    case = workflow.get_case(db, case_id)
    default_subject, default_body = template(case)
    broker = db.scalar(select(Broker).where(Broker.name == case.result.counterparty))
    draft = EmailDraft(case_id=case.id, to_address=(broker.email if broker else None) or "",
                       subject=subject or default_subject, body=body or default_body,
                       created_by=user.id)
    db.add(draft)
    workflow.event(db, case, user, "EMAIL", "Email draft created")
    db.flush()
    audit.record(db, user, "email.draft", "email", draft.id)
    db.commit()
    return draft


def _locked(db: Session, draft_id: str) -> EmailDraft:
    draft = db.scalar(select(EmailDraft).where(EmailDraft.id == draft_id).with_for_update())
    if not draft:
        raise not_found("Email draft")
    if draft.status != "DRAFT":
        raise conflict("This email is already sent or its delivery is unconfirmed")
    return draft


def update(db: Session, user: User, draft_id: str, to_address: str, subject: str, body: str):
    draft = _locked(db, draft_id)
    if any(c in to_address + subject for c in "\r\n"):
        raise invalid("Address and subject must be single lines")
    draft.to_address, draft.subject, draft.body = to_address, subject, body
    audit.record(db, user, "email.edit", "email", draft.id, to=to_address)
    db.commit()
    return draft


def send(db: Session, user: User, draft_id: str) -> EmailDraft:
    s = get_settings()
    if not s.smtp_host or not s.smtp_from:
        raise AppError(503, "EMAIL_NOT_CONFIGURED",
                       "No email server is configured. Copy the draft and send it yourself.")
    draft = _locked(db, draft_id)
    if not draft.to_address or "@" not in draft.to_address or "," in draft.to_address:
        raise invalid("Enter one valid recipient address first")
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = s.smtp_from, draft.to_address, draft.subject
    message.set_content(draft.body)
    # Record intent first: a crash mid-send must not allow a silent second send.
    draft.status, draft.sent_by = "SENDING", user.id
    audit.record(db, user, "email.send_attempt", "email", draft.id, to=draft.to_address)
    db.commit()
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            if s.smtp_starttls:
                smtp.starttls()
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("email delivery failed: %s", type(exc).__name__)
        draft.status, draft.sent_by = "DRAFT", None
        audit.record(db, user, "email.send_failed", "email", draft.id, error=type(exc).__name__)
        db.commit()
        raise AppError(502, "EMAIL_FAILED", "The mail server did not accept the message") from exc
    draft.status, draft.sent_at = "SENT", now()
    workflow.event(db, db.get(Case, draft.case_id), user, "EMAIL",
                   f"Email sent to {draft.to_address}")
    audit.record(db, user, "email.sent", "email", draft.id, to=draft.to_address)
    db.commit()
    return draft
