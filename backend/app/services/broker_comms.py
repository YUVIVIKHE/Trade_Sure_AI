"""Phase 17: Broker email automation with sandbox inbox, dedup, correlation, and maker-checker outbound."""
from __future__ import annotations

import base64
import email
import email.policy
import hashlib
import imaplib
import logging
import re
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, conflict, forbidden, invalid, not_found
from ..models import (AiAnalysis, Broker, BrokerMessage, Case, Document, Result,
                      Trade, User, now, uid)
from . import activity, audit, documents, emails, workflow
from .storage import storage

log = logging.getLogger(__name__)
ALLOWED_ATTACHMENTS = {"csv", "xlsx", "xls", "pdf", "docx", "xml", "json", "txt", "eml", "png", "jpg", "jpeg"}
AMENDMENT_EXTENSIONS = {"csv", "xlsx", "xls", "pdf", "docx", "xml", "json", "eml"}
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _dedup_hash(from_addr: str, subject: str, body: str, attachment_shas: list[str]) -> str:
    payload = "|".join([
        (from_addr or "").strip().lower(),
        " ".join((subject or "").strip().split()),
        (body or "").strip(),
        ",".join(sorted(attachment_shas)),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _check_single_header(value: str, label: str) -> None:
    if any(ch in (value or "") for ch in "\r\n"):
        raise invalid(f"{label} must be a single line")


def _check_allowlist(address: str) -> None:
    settings = get_settings()
    raw = (settings.email_allowed_domains or "").strip()
    if not raw:
        return
    allowed = {part.strip().lower().lstrip("@") for part in raw.split(",") if part.strip()}
    if not allowed:
        return
    domain = address.rsplit("@", 1)[-1].strip().lower() if "@" in address else ""
    if domain not in allowed:
        raise invalid(f"Recipient domain '{domain or 'unknown'}' is not in EMAIL_ALLOWED_DOMAINS")


def _store_attachments(msg_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    settings = get_settings()
    max_bytes = settings.email_max_attachment_mb * 1024 * 1024
    stored = []
    for idx, item in enumerate(items):
        filename = documents.safe_filename(item.get("filename") or f"attachment_{idx}.bin")
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ALLOWED_ATTACHMENTS:
            raise invalid(f"Attachment type '.{ext or 'none'}' is not permitted")
        data = item.get("bytes")
        if data is None and item.get("content_base64") is not None:
            try:
                data = base64.b64decode(item["content_base64"], validate=True)
            except Exception as exc:
                raise invalid(f"Attachment '{filename}' is not valid base64") from exc
        if not data or len(data) > max_bytes:
            raise invalid(f"Attachment '{filename}' must be non-empty and <= {settings.email_max_attachment_mb} MB")
        digest = hashlib.sha256(data).hexdigest()
        key = f"broker_attachments/{msg_id}_{idx}.{ext}"
        storage().put(key, data)
        stored.append({
            "filename": filename, "extension": ext, "size": len(data),
            "sha256": digest, "storage_key": key,
            "document_id": None, "amendment_id": None, "amendment_status": None,
        })
    return stored


def _correlate(db: Session, *, from_address: str, subject: str, body: str,
               in_reply_to: str | None) -> tuple[str | None, str | None, str | None, str, str]:
    """Returns (case_id, result_id, broker_id, correlation_status, notes)."""
    # Resolve broker from sender address/domain when configured.
    broker_id = None
    sender = (from_address or "").strip().lower()
    for broker in db.scalars(select(Broker).where(Broker.is_active)):
        if broker.email and broker.email.strip().lower() == sender:
            broker_id = broker.id
            break

    # 1. Exact thread header correlation (In-Reply-To -> outbound Message-ID)
    if in_reply_to:
        clean_ref = in_reply_to.strip()
        bare = clean_ref.strip("<>")
        prior = db.scalar(select(BrokerMessage).where(
            BrokerMessage.direction == "OUTBOUND",
            BrokerMessage.message_id.in_((clean_ref, bare, f"<{bare}>")),
        ))
        if prior and prior.case_id:
            return (prior.case_id, prior.result_id, broker_id or prior.broker_id,
                    "EXACT_MATCH", f"Correlated via In-Reply-To header ({clean_ref}).")

    # 2. Trade reference matching in subject/body across open/existing cases
    haystack = f"{subject or ''}\n{body or ''}".upper()
    cases = list(db.scalars(select(Case)))
    matched: list[tuple[Case, Result]] = []
    seen_refs: set[str] = set()
    for case in cases:
        res = case.result
        if not res or not res.trade_ref:
            continue
        ref = res.trade_ref.strip().upper()
        pattern = r"(?<![A-Z0-9])" + re.escape(ref) + r"(?![A-Z0-9])"
        if re.search(pattern, haystack):
            matched.append((case, res))
            seen_refs.add(ref)

    if len(matched) == 1:
        case, res = matched[0]
        return (case.id, res.id, broker_id,
                "EXACT_MATCH", f"Correlated via unique trade reference {res.trade_ref}.")
    if len(matched) > 1:
        refs = sorted(seen_refs)
        return (None, None, broker_id,
                "AMBIGUOUS", f"Multiple cases matched ({len(matched)} cases, refs: {', '.join(refs[:5])}); manual correlation required.")
    return (None, None, broker_id,
            "UNMATCHED", "No matching outbound thread or trade reference found; manual correlation required.")


# --- Outbound draft -> approval -> controlled send ---

def create_draft(db: Session, user: User, case_id: str, *, to_address: str | None = None,
                 subject: str | None = None, body: str | None = None,
                 use_ai: bool = False) -> BrokerMessage:
    case = workflow.get_case(db, case_id)
    default_subject, default_body = emails.template(case)
    if use_ai and not body:
        latest = db.scalar(select(AiAnalysis).where(AiAnalysis.case_id == case.id)
                           .order_by(AiAnalysis.created_at.desc()).limit(1))
        if not latest:
            raise invalid("Run an investigation before using its clarification text")
        body = latest.output.get("broker_clarification_request") or default_body
    broker = db.scalar(select(Broker).where(Broker.name == case.result.counterparty))
    recipient = (to_address if to_address is not None else (broker.email if broker else "")) or ""
    subj = subject or default_subject
    txt = body or default_body
    _check_single_header(recipient, "Recipient address")
    _check_single_header(subj, "Subject")
    settings = get_settings()
    msg_id = f"<{uid()}@tradesure.local>"
    msg = BrokerMessage(
        id=uid(), direction="OUTBOUND",
        channel="SMTP" if settings.email_mode == "smtp" else "SANDBOX",
        case_id=case.id, result_id=case.result_id,
        broker_id=broker.id if broker else None,
        message_id=msg_id, thread_key=f"case:{case.id}",
        from_address=settings.smtp_from or "reconcile@sandbox.local",
        to_address=recipient.strip(), subject=subj.strip(), body=txt,
        attachments=[], status="DRAFT",
        dedup_hash=_dedup_hash(settings.smtp_from or "reconcile@sandbox.local", subj, txt, []),
        correlation_status="EXACT_MATCH",
        correlation_notes="Draft created directly from exception case.",
        max_attempts=settings.email_max_retries,
        created_by=user.id, created_at=now(), updated_at=now(),
    )
    db.add(msg)
    workflow.event(db, case, user, "EMAIL", f"Broker email draft created ({msg.channel})")
    db.flush()
    audit.record(db, user, "broker_email.draft", "broker_message", msg.id,
                 case_id=case.id, channel=msg.channel)
    db.commit()
    return msg


def edit_draft(db: Session, user: User, message_id: str, *, to_address: str,
               subject: str, body: str) -> BrokerMessage:
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "OUTBOUND" or msg.status not in ("DRAFT", "REJECTED"):
        raise conflict("Only draft or rejected outbound messages can be edited")
    _check_single_header(to_address, "Recipient address")
    _check_single_header(subject, "Subject")
    msg.to_address = to_address.strip()
    msg.subject = subject.strip()
    msg.body = body
    msg.dedup_hash = _dedup_hash(msg.from_address, msg.subject, msg.body, [])
    msg.status = "DRAFT"
    audit.record(db, user, "broker_email.edit", "broker_message", msg.id, to=msg.to_address)
    db.commit()
    return msg


def request_approval(db: Session, user: User, message_id: str) -> BrokerMessage:
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "OUTBOUND" or msg.status != "DRAFT":
        raise conflict("Only outbound drafts can be submitted for approval")
    if not EMAIL_RE.fullmatch(msg.to_address or ""):
        raise invalid("Enter one valid recipient email address before requesting approval")
    _check_allowlist(msg.to_address)
    msg.status = "PENDING_APPROVAL"
    msg.approval_requested_by = user.id
    msg.approved_by = None
    msg.approved_at = None
    msg.decision_comment = None
    if msg.case_id:
        activity.emit(db, actor_id=user.id, case_id=msg.case_id,
                      stage="BROKER_EMAIL", event_type="BROKER_EMAIL_APPROVAL_REQUESTED",
                      status="WAITING_INPUT", message=f"Outbound broker email awaiting approval ({msg.to_address})",
                      dedup_key=f"broker-msg:{msg.id}:approval-req:{uid()}",
                      related_type="broker_message", related_id=msg.id)
    audit.record(db, user, "broker_email.request_approval", "broker_message", msg.id, to=msg.to_address)
    db.commit()
    return msg


def decide_approval(db: Session, user: User, message_id: str, *, approve: bool,
                    comment: str) -> BrokerMessage:
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "OUTBOUND" or msg.status != "PENDING_APPROVAL":
        raise conflict("This message is not pending approval")
    if msg.approval_requested_by == user.id:
        raise forbidden("You cannot approve or reject your own outbound broker message (maker-checker)")
    msg.approved_by = user.id
    msg.approved_at = now()
    msg.decision_comment = comment
    msg.status = "APPROVED" if approve else "REJECTED"
    if msg.case_id:
        activity.emit(db, actor_id=user.id, case_id=msg.case_id,
                      stage="BROKER_EMAIL",
                      event_type="BROKER_EMAIL_APPROVED" if approve else "BROKER_EMAIL_REJECTED",
                      status="DONE" if approve else "FAILED",
                      message=f"Outbound broker email {msg.status.lower()}: {comment[:200]}",
                      dedup_key=f"broker-msg:{msg.id}:decision:{uid()}",
                      related_type="broker_message", related_id=msg.id)
    audit.record(db, user, f"broker_email.{'approve' if approve else 'reject'}",
                 "broker_message", msg.id, comment=comment)
    db.commit()
    return msg


def dispatch(db: Session, message_id: str, *, actor: User | None = None) -> BrokerMessage:
    """Deliver an approved outbound message once via sandbox or authorized SMTP."""
    settings = get_settings()
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "OUTBOUND":
        raise invalid("Only outbound messages can be sent")
    if msg.status == "SENT":
        raise conflict("Message was already sent")
    if msg.status not in ("APPROVED", "QUEUED", "RETRY_PENDING"):
        raise conflict("Outbound broker messages require independent approval before sending",
                       "APPROVAL_REQUIRED")
    if msg.attempts >= msg.max_attempts:
        msg.status = "FAILED"
        msg.last_error = "Maximum delivery attempts reached"
        db.commit()
        raise conflict("Maximum delivery attempts reached")
    if not EMAIL_RE.fullmatch(msg.to_address or ""):
        raise invalid("Invalid recipient email address")
    _check_allowlist(msg.to_address)

    if settings.email_mode == "smtp" and (not settings.smtp_host or not settings.smtp_from):
        raise AppError(503, "EMAIL_NOT_CONFIGURED",
                       "SMTP mode selected but SMTP_HOST / SMTP_FROM are not configured.")

    msg.attempts += 1
    msg.status = "SENDING"
    msg.channel = "SMTP" if settings.email_mode == "smtp" else "SANDBOX"
    audit.record(db, actor, "broker_email.send_attempt", "broker_message", msg.id,
                 attempt=msg.attempts, channel=msg.channel, to=msg.to_address)
    db.commit()

    if settings.email_mode == "sandbox":
        msg.status = "SENT"
        msg.sent_at = now()
        msg.next_retry_at = None
        msg.last_error = None
    else:
        mime = EmailMessage()
        mime["From"] = settings.smtp_from
        mime["To"] = msg.to_address
        mime["Subject"] = msg.subject
        mime["Message-ID"] = msg.message_id
        if msg.in_reply_to:
            mime["In-Reply-To"] = msg.in_reply_to
        mime.set_content(msg.body)
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
                if settings.smtp_starttls:
                    smtp.starttls()
                if settings.smtp_username:
                    smtp.login(settings.smtp_username, settings.smtp_password)
                smtp.send_message(mime)
            msg.status = "SENT"
            msg.sent_at = now()
            msg.next_retry_at = None
            msg.last_error = None
        except (OSError, smtplib.SMTPException) as exc:
            err_name = type(exc).__name__
            log.warning("broker email delivery failed: %s", err_name)
            msg.last_error = err_name
            if msg.attempts < msg.max_attempts:
                msg.status = "RETRY_PENDING"
                msg.next_retry_at = now() + timedelta(seconds=30 * (2 ** msg.attempts))
            else:
                msg.status = "FAILED"
                msg.next_retry_at = None
            if msg.case_id:
                activity.emit(db, actor_id=actor.id if actor else None, case_id=msg.case_id,
                              stage="BROKER_EMAIL", event_type="BROKER_EMAIL_DELIVERY_FAILED",
                              status=msg.status, message=f"Broker email delivery failed ({err_name}); attempt {msg.attempts}/{msg.max_attempts}",
                              dedup_key=f"broker-msg:{msg.id}:attempt:{msg.attempts}:failed",
                              related_type="broker_message", related_id=msg.id, attempt=msg.attempts)
            audit.record(db, actor, "broker_email.send_failed", "broker_message", msg.id,
                         attempt=msg.attempts, error=err_name, status=msg.status)
            db.commit()
            raise AppError(502, "EMAIL_FAILED", "The mail server did not accept the message") from exc

    if msg.case_id:
        case = db.get(Case, msg.case_id)
        if case:
            workflow.event(db, case, actor, "EMAIL",
                           f"Broker email sent ({msg.channel}) to {msg.to_address}")
            if case.status in ("OPEN", "ASSIGNED", "IN_PROGRESS"):
                case.status = "PENDING_BROKER"
    audit.record(db, actor, "broker_email.sent", "broker_message", msg.id,
                 channel=msg.channel, to=msg.to_address, attempts=msg.attempts)
    db.commit()
    return msg


def retry_outbound(db: Session, user: User, message_id: str) -> BrokerMessage:
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "OUTBOUND" or msg.status not in ("RETRY_PENDING", "FAILED"):
        raise conflict("Only retry-pending or failed outbound messages can be retried")
    if msg.attempts >= msg.max_attempts:
        raise conflict("Retry limit exhausted for this message")
    msg.status = "QUEUED"
    audit.record(db, user, "broker_email.retry", "broker_message", msg.id, attempts=msg.attempts)
    db.commit()
    return msg


# --- Inbound inbox (sandbox JSON, .eml, and real IMAP polling) ---

def ingest_inbound(db: Session, *, from_address: str, to_address: str, subject: str,
                   body: str, message_id: str | None = None, in_reply_to: str | None = None,
                   attachments: list[dict[str, Any]] | None = None,
                   channel: str = "SANDBOX", actor: User | None = None) -> tuple[BrokerMessage, bool]:
    """Store & correlate an inbound broker email idempotently. Returns (message, is_duplicate)."""
    _check_single_header(from_address, "Sender address")
    _check_single_header(subject, "Subject")
    raw_atts = attachments or []
    att_hashes = []
    prepared_atts = []
    for item in raw_atts:
        data = item.get("bytes")
        if data is None and item.get("content_base64") is not None:
            try:
                data = base64.b64decode(item["content_base64"], validate=True)
            except Exception as exc:
                raise invalid("Attachment content is not valid base64") from exc
        if data is None:
            continue
        att_hashes.append(hashlib.sha256(data).hexdigest())
        prepared_atts.append({"filename": item.get("filename") or "attachment.bin", "bytes": data})

    d_hash = _dedup_hash(from_address, subject, body, att_hashes)
    rfc_id = (message_id or "").strip() or f"<in-{d_hash[:32]}@sandbox.local>"

    # Deduplicate by Message-ID OR identical content hash.
    existing = db.scalar(select(BrokerMessage).where(BrokerMessage.message_id == rfc_id))
    if not existing:
        existing = db.scalar(select(BrokerMessage).where(
            BrokerMessage.direction == "INBOUND", BrokerMessage.dedup_hash == d_hash))
    if existing:
        audit.record(db, actor, "broker_email.inbound_duplicate", "broker_message", existing.id,
                     message_id=rfc_id)
        db.commit()
        return existing, True

    row_id = uid()
    stored_atts = _store_attachments(row_id, prepared_atts)
    case_id, result_id, broker_id, corr_status, corr_notes = _correlate(
        db, from_address=from_address, subject=subject, body=body, in_reply_to=in_reply_to)
    msg = BrokerMessage(
        id=row_id, direction="INBOUND", channel=channel,
        case_id=case_id, result_id=result_id, broker_id=broker_id,
        message_id=rfc_id, in_reply_to=in_reply_to.strip() if in_reply_to else None,
        thread_key=f"case:{case_id}" if case_id else None,
        from_address=from_address.strip(), to_address=(to_address or "reconcile@sandbox.local").strip(),
        subject=subject.strip(), body=body or "", attachments=stored_atts,
        status="CORRELATED" if corr_status == "EXACT_MATCH" else "UNMATCHED",
        dedup_hash=d_hash, correlation_status=corr_status, correlation_notes=corr_notes,
        received_at=now(), created_by=actor.id if actor else None,
        created_at=now(), updated_at=now(),
    )
    db.add(msg)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        dup = db.scalar(select(BrokerMessage).where(BrokerMessage.message_id == rfc_id))
        if dup:
            return dup, True
        raise
    if case_id:
        case = db.get(Case, case_id)
        if case:
            workflow.event(db, case, actor, "EMAIL",
                           f"Inbound broker reply received ({channel}) from {msg.from_address}; {len(stored_atts)} attachment(s)")
    activity.emit(db, actor_id=actor.id if actor else None, case_id=case_id,
                  stage="BROKER_EMAIL", event_type="BROKER_EMAIL_RECEIVED",
                  status="DONE" if corr_status == "EXACT_MATCH" else "NEEDS_REVIEW",
                  message=f"Inbound broker message ({corr_status}): {msg.subject[:120]}",
                  dedup_key=f"broker-msg:{msg.id}:received",
                  related_type="broker_message", related_id=msg.id,
                  details={"channel": channel, "correlation_status": corr_status,
                           "attachment_count": len(stored_atts)})
    audit.record(db, actor, "broker_email.inbound_received", "broker_message", msg.id,
                 channel=channel, correlation_status=corr_status, case_id=case_id)
    db.commit()
    return msg, False


def ingest_eml(db: Session, raw_bytes: bytes, *, actor: User | None = None,
               channel: str = "SANDBOX") -> tuple[BrokerMessage, bool]:
    parsed = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw_bytes)
    from_addr = str(parsed.get("From") or "").strip()
    match_email = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", from_addr)
    from_clean = match_email.group(0) if match_email else (from_addr or "unknown@broker.invalid")
    to_addr = str(parsed.get("To") or "reconcile@sandbox.local").strip()
    subject = str(parsed.get("Subject") or "(no subject)").strip()
    rfc_id = str(parsed.get("Message-ID") or "").strip() or None
    in_reply_to = str(parsed.get("In-Reply-To") or "").strip() or None
    body_part = parsed.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content() if body_part else ""
    attachments = []
    for part in parsed.iter_attachments():
        fname = part.get_filename() or "attachment.bin"
        content = part.get_payload(decode=True)
        if content:
            attachments.append({"filename": fname, "bytes": content})
    return ingest_inbound(
        db, from_address=from_clean, to_address=to_addr, subject=subject, body=str(body),
        message_id=rfc_id, in_reply_to=in_reply_to, attachments=attachments,
        channel=channel, actor=actor,
    )


def correlate_manual(db: Session, user: User, message_id: str, case_id: str,
                     note: str = "") -> BrokerMessage:
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "INBOUND":
        raise invalid("Only inbound messages can be manually correlated")
    case = workflow.get_case(db, case_id)
    msg.case_id = case.id
    msg.result_id = case.result_id
    msg.thread_key = f"case:{case.id}"
    msg.status = "CORRELATED"
    msg.correlation_status = "EXACT_MATCH"
    msg.correlation_notes = (note or f"Manually correlated to {case.result.trade_ref}.").strip()
    workflow.event(db, case, user, "EMAIL", f"Inbound broker message manually linked: {msg.subject}")
    audit.record(db, user, "broker_email.correlate", "broker_message", msg.id, case_id=case.id)
    db.commit()
    return msg


def process_amendment_attachments(db: Session, user: User, message_id: str) -> dict:
    """Extract attached confirmations and link matching amendment evidence without auto-approving."""
    msg = db.scalar(select(BrokerMessage).where(BrokerMessage.id == message_id).with_for_update())
    if not msg:
        raise not_found("Broker message")
    if msg.direction != "INBOUND":
        raise invalid("Only inbound broker messages carry confirmation amendments")
    if not msg.case_id:
        raise conflict("Correlate this inbound message to a case before processing amendments")
    case = workflow.get_case(db, msg.case_id)
    updated_atts = []
    outcomes = []
    for att in list(msg.attachments or []):
        ext = (att.get("extension") or "").lower()
        if ext not in AMENDMENT_EXTENSIONS:
            updated_atts.append(att)
            continue
        if att.get("amendment_id"):
            updated_atts.append(att)
            outcomes.append({"filename": att["filename"], "status": "ALREADY_LINKED",
                             "document_id": att.get("document_id"),
                             "amendment_id": att["amendment_id"]})
            continue
        raw = storage().get(att["storage_key"])
        existing_doc = db.scalar(select(Document).where(
            Document.sha256 == att["sha256"], Document.status != "FAILED"))
        if existing_doc:
            doc = existing_doc
        else:
            try:
                doc = documents.create(db, user, att["filename"], raw, "BROKER_CONFIRMATION")
                documents.process(db, doc.id)
                db.refresh(doc)
            except AppError as exc:
                att_copy = {**att, "amendment_status": f"NEEDS_REVIEW:{exc.code}"}
                outcomes.append({"filename": att["filename"], "status": "NEEDS_REVIEW",
                                 "reason": exc.message})
                updated_atts.append(att_copy)
                continue
        att_copy = {**att, "document_id": doc.id}
        trades_rows = list(db.scalars(select(Trade).where(
            Trade.document_id == doc.id, Trade.direction == "INBOUND")))
        matching_rows = [t for t in trades_rows if (t.trade_ref or "").upper() == case.result.trade_ref.upper()]
        if len(matching_rows) == 1:
            try:
                amendment = workflow.link_amendment(
                    db, user, case.id, doc.id, matching_rows[0].id,
                    f"Received via broker message {msg.message_id}",
                )
                att_copy["amendment_id"] = amendment.id
                att_copy["amendment_status"] = "LINKED"
                outcomes.append({"filename": att["filename"], "status": "LINKED",
                                 "document_id": doc.id, "amendment_id": amendment.id})
            except AppError as exc:
                att_copy["amendment_status"] = f"NEEDS_REVIEW:{exc.code}"
                outcomes.append({"filename": att["filename"], "status": "NEEDS_REVIEW",
                                 "document_id": doc.id, "reason": exc.message})
        elif len(matching_rows) > 1:
            att_copy["amendment_status"] = "AMBIGUOUS_ROWS"
            outcomes.append({"filename": att["filename"], "status": "AMBIGUOUS_ROWS",
                             "document_id": doc.id})
        else:
            att_copy["amendment_status"] = "NO_MATCHING_TRADE_REF"
            outcomes.append({"filename": att["filename"], "status": "NO_MATCHING_TRADE_REF",
                             "document_id": doc.id})
        updated_atts.append(att_copy)
    msg.attachments = updated_atts
    audit.record(db, user, "broker_email.process_amendment", "broker_message", msg.id,
                 case_id=case.id, outcomes=outcomes)
    db.commit()
    return {"message_id": msg.id, "case_id": case.id, "outcomes": outcomes}


def poll_imap(db: Session, *, actor: User | None = None) -> dict:
    """Poll configured IMAP mailbox safely; raises 503 when unconfigured."""
    settings = get_settings()
    if not settings.imap_host or not settings.imap_username:
        raise AppError(503, "IMAP_NOT_CONFIGURED",
                       "IMAP mailbox is not configured; use the sandbox inbound inbox instead.")
    imported = duplicates = errors = 0
    cls = imaplib.IMAP4_SSL if settings.imap_use_ssl else imaplib.IMAP4
    try:
        with cls(settings.imap_host, settings.imap_port, timeout=20) as client:
            client.login(settings.imap_username, settings.imap_password)
            client.select(settings.imap_folder)
            status, data = client.search(None, "UNSEEN")
            if status != "OK":
                return {"imported": 0, "duplicates": 0, "errors": 1}
            uids = (data[0] or b"").split()
            for uid_bytes in uids:
                try:
                    f_status, msg_data = client.fetch(uid_bytes, "(RFC822)")
                    if f_status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                        errors += 1
                        continue
                    _, is_dup = ingest_eml(db, msg_data[0][1], actor=actor, channel="IMAP")
                    if is_dup:
                        duplicates += 1
                    else:
                        imported += 1
                    client.store(uid_bytes, "+FLAGS", "\\Seen")
                except Exception as exc:
                    db.rollback()
                    errors += 1
                    log.warning("imap message ingestion failed: %s", type(exc).__name__)
    except (OSError, imaplib.IMAP4.error) as exc:
        log.warning("imap polling failed: %s", type(exc).__name__)
        raise AppError(502, "IMAP_FAILED", "Could not poll the configured IMAP mailbox") from exc
    return {"imported": imported, "duplicates": duplicates, "errors": errors}
