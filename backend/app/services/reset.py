"""Empties the working data so a demonstration or test can be run again from the start.

Never available in production: there the audit trail and history must be kept.
"""
import logging

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError
from ..models import Attachment, Document, User
from . import audit
from .storage import storage

log = logging.getLogger(__name__)

# Users, roles, sessions, brokers, matching rules and policy documents are kept.
# No CASCADE: a new table that points at one of these fails loudly until it is listed.
TABLES = ("settlement_assessments", "risk_assessments", "broker_messages", "bulk_import_jobs",
          "case_amendments", "evidence_passport_snapshots", "documents", "document_processing_jobs",
          "trades", "trade_corrections", "reconciliation_batches", "reconciliation_results", "workflow_cases", "case_events",
          "tickets", "ticket_attachments", "email_drafts", "approval_requests", "ai_analyses",
          "agent_executions", "investigation_runs",
          "workflow_events",
          "audit_logs")


def allowed(user: User) -> bool:
    return user.role == "ADMIN" and get_settings().environment != "production"


def clear_data(db: Session, user: User) -> dict:
    if not allowed(user):
        raise AppError(403, "FORBIDDEN", "Only an administrator can clear data, "
                                         "and never in production.")
    db.execute(text(f"LOCK TABLE {', '.join(TABLES)} IN ACCESS EXCLUSIVE MODE"))
    keys = [*db.scalars(select(Document.storage_key)), *db.scalars(select(Attachment.storage_key))]
    documents = len(db.scalars(select(Document.id)).all())
    db.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY"))
    audit.record(db, user, "data.reset", "system", None, documents=documents)
    db.commit()
    # files go last: if the database step fails, nothing has been lost
    for key in keys:
        try:
            storage().delete(key)
        except Exception as exc:
            log.warning("Could not delete a stored file: %s", type(exc).__name__)
    return {"documents_removed": documents}
