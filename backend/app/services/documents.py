import hashlib
import logging
import re

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, conflict, invalid, not_found
from ..engine.normalize import DECIMAL_FIELDS, FIELDS
from ..extraction.pipeline import BANK_RECORD, BROKER_CONFIRMATION, SUPPORTING, classify, standardize
from ..extraction.readers import ExtractionError, check_content, extract
from ..models import Broker, Document, ProcessingJob, Trade, User, now, uid
from . import activity, audit, jobs
from .storage import storage

log = logging.getLogger(__name__)
DOC_TYPES = (BROKER_CONFIRMATION, BANK_RECORD, SUPPORTING)
DIRECTION = {BROKER_CONFIRMATION: "INBOUND", BANK_RECORD: "OUTBOUND"}


def safe_filename(name: str) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    return re.sub(r"[^\w.\- ()]", "_", base).strip(". ")[:200] or "upload"


def aliases(db: Session) -> dict[str, str]:
    out = {}
    for broker in db.scalars(select(Broker).where(Broker.is_active)):
        for spelling in [broker.name, *broker.aliases]:
            out[spelling.strip().lower()] = broker.name
    return out


def create(db: Session, user: User, filename: str, data: bytes, declared_type: str | None) -> Document:
    settings = get_settings()
    if declared_type and declared_type not in DOC_TYPES:
        raise invalid(f"document type must be one of {DOC_TYPES}")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", f"Files are limited to {settings.max_upload_mb} MB")
    name = safe_filename(filename)
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    try:
        check_content(extension, data)
    except ExtractionError as exc:
        raise invalid(str(exc)) from exc

    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Document).where(Document.sha256 == digest, Document.status != "FAILED"))
    if existing:
        raise conflict(f"This file was already uploaded as '{existing.filename}'",
                       "DUPLICATE_UPLOAD", {"document_id": existing.id})
    document = Document(id=uid(), filename=name, extension=extension, size=len(data),
                        sha256=digest, declared_type=declared_type, uploaded_by=user.id,
                        status="QUEUED")
    document.storage_key = f"documents/{document.id}.{extension}"
    storage().put(document.storage_key, data)
    db.add(document)
    activity.emit(db, document_id=document.id, actor_id=user.id, stage="UPLOAD",
                  event_type="UPLOAD_RECEIVED", status="DONE", message="Document upload validated and stored",
                  dedup_key=f"document:{document.id}:uploaded", related_type="document",
                  related_id=document.id)
    activity.emit(db, document_id=document.id, actor_id=user.id, stage="PROCESSING",
                  event_type="PROCESSING_QUEUED", status="QUEUED", message="Document processing queued",
                  dedup_key=f"document:{document.id}:queued", related_type="document",
                  related_id=document.id)
    audit.record(db, user, "document.upload", "document", document.id, filename=name, sha256=digest)
    try:
        db.commit()
    except IntegrityError as exc:  # the same bytes uploaded concurrently
        db.rollback()
        storage().delete(document.storage_key)
        raise conflict("This file is already being processed", "DUPLICATE_UPLOAD") from exc
    return document


def process(db: Session, document_id: str) -> None:
    """Idempotent: only a QUEUED document is picked up, under a row lock."""
    document = db.scalar(select(Document).where(Document.id == document_id).with_for_update())
    if document is None or document.status != "QUEUED":
        db.rollback()
        return
    document.status, document.error = "PROCESSING", None
    document.attempts += 1
    document.started_at = now()
    attempt = document.attempts
    activity.emit(db, document_id=document.id, stage="PROCESSING", event_type="PROCESSING_STARTED",
                  status="RUNNING", message="Document processing started",
                  dedup_key=f"document:{document.id}:attempt:{attempt}:started",
                  related_type="document", related_id=document.id, attempt=attempt)
    activity.transition(db, f"document:{document.id}:queued", "DONE",
                        "Document processing started")
    db.commit()
    stage = "READ"

    def step(name: str, message: str = "", status: str = "DONE"):
        db.add(ProcessingJob(document_id=document_id, attempt=attempt, stage=name,
                             status=status, message=message))
        db.commit()

    try:
        data = storage().get(document.storage_key)
        step("READ", f"{len(data)} bytes")
        if document.declared_type == SUPPORTING:
            document.doc_type, document.status = SUPPORTING, "EXTRACTED"
            step("CLASSIFY", "Stored as supporting documentation; no trades extracted")
            activity.emit(db, document_id=document.id, stage="EXTRACTION",
                          event_type="EXTRACTION_COMPLETED", status="DONE",
                          message="Supporting document validated and stored",
                          dedup_key=f"document:{document.id}:attempt:{attempt}:completed",
                          related_type="document", related_id=document.id, attempt=attempt)
            activity.transition(db, f"document:{document.id}:attempt:{attempt}:started", "DONE")
            db.commit()
            return
        stage = "EXTRACT"
        extraction = extract(document.extension, data)
        step("EXTRACT", f"{len(extraction.records)} rows via {extraction.method}")

        stage = "CLASSIFY"
        detected = classify(extraction.text)
        declared = document.declared_type
        warnings = list(extraction.warnings)
        if declared and detected and declared != detected:
            warnings.append(f"You chose {declared} but the content looks like {detected}. "
                            "Confirm the document type.")
            doc_type = None
        else:
            doc_type = declared or detected
        if doc_type is None and not warnings:
            warnings.append("The content does not say whether this is a broker confirmation "
                            "or a bank record. Choose the document type.")
        step("CLASSIFY", doc_type or "needs a person to choose")

        stage = "STANDARDIZE"
        db.execute(delete(Trade).where(Trade.document_id == document_id))
        known = aliases(db)
        threshold = get_settings().ocr_confidence_threshold
        flagged = 0
        for index, raw in enumerate(extraction.records):
            normalized = standardize(raw, extraction.method, known, threshold)
            values = dict(normalized.values)
            flagged += normalized.status != "VALID"
            db.add(Trade(
                document_id=document_id, direction=DIRECTION.get(doc_type), row_no=index,
                page=raw.page, confidence=raw.confidence,
                raw={k: None if v is None else str(v) for k, v in raw.values.items()},
                issues=[i.as_dict() for i in normalized.issues],
                validation_status=normalized.status, **values))
        db.flush()
        mark_duplicates(db, document_id)
        # records and the final status commit together: no half-processed document
        document.doc_type, document.method = doc_type, extraction.method
        document.page_count, document.warnings = extraction.page_count, warnings
        document.status = "EXTRACTED" if doc_type else "NEEDS_CLASSIFICATION"
        audit.record(db, None, "document.processed", "document", document_id,
                     records=len(extraction.records), flagged=flagged)
        db.add(ProcessingJob(document_id=document_id, attempt=attempt, stage="STANDARDIZE",
                             status="DONE",
                             message=f"{len(extraction.records)} records, {flagged} need attention"))
        step("STORE", document.status)
        activity.emit(db, document_id=document.id, stage="EXTRACTION",
                      event_type="EXTRACTION_REVIEW_REQUIRED" if flagged else "EXTRACTION_COMPLETED",
                      status="WAITING_INPUT" if flagged or not doc_type else "DONE",
                      message=(f"{len(extraction.records)} extracted rows; {flagged} require review"
                               if flagged else f"{len(extraction.records)} rows extracted"),
                      dedup_key=f"document:{document.id}:attempt:{attempt}:completed",
                      related_type="document", related_id=document.id, attempt=attempt,
                      details={"record_count": len(extraction.records), "review_count": flagged})
        activity.transition(db, f"document:{document.id}:attempt:{attempt}:started", "DONE")
        db.commit()
    except ExtractionError as exc:
        db.rollback()
        _fail(db, document_id, attempt, stage, str(exc))
    except Exception:
        db.rollback()
        # back to QUEUED so the worker's retry can pick it up
        db.get(Document, document_id).status = "QUEUED"
        activity.transition(db, f"document:{document_id}:attempt:{attempt}:started", "RETRYING",
                            "Document processing failed transiently; retry is queued")
        db.commit()
        raise


def _fail(db: Session, document_id: str, attempt: int, stage: str, message: str) -> None:
    document = db.get(Document, document_id)
    document.status, document.error = "FAILED", message
    db.add(ProcessingJob(document_id=document_id, attempt=attempt, stage=stage, status="FAILED",
                         message=message))
    activity.emit(db, document_id=document_id, stage="PROCESSING", event_type="PROCESSING_FAILED",
                  status="FAILED", message=message,
                  dedup_key=f"document:{document_id}:attempt:{attempt}:failed",
                  related_type="document", related_id=document_id, attempt=attempt)
    activity.transition(db, f"document:{document_id}:queued", "FAILED", message)
    activity.transition(db, f"document:{document_id}:attempt:{attempt}:started", "FAILED", message)
    audit.record(db, None, "document.failed", "document", document_id, stage=stage, error=message)
    db.commit()


def give_up(db: Session, document_id: str, message: str) -> None:
    """Dead letter: retries are exhausted. The document stays visible and can be retried."""
    document = db.get(Document, document_id)
    if document and document.status in ("QUEUED", "PROCESSING"):
        _fail(db, document_id, document.attempts, "WORKER", message)


def mark_duplicates(db: Session, document_id: str) -> None:
    trades = db.scalars(select(Trade).where(Trade.document_id == document_id)).all()
    seen: dict[str, int] = {}
    for trade in trades:
        if trade.trade_ref:
            seen[trade.trade_ref] = seen.get(trade.trade_ref, 0) + 1
    for trade in trades:
        trade.duplicate_indicator = seen.get(trade.trade_ref, 0) > 1


def retry(db: Session, user: User, document_id: str) -> Document:
    document = db.scalar(select(Document).where(Document.id == document_id).with_for_update())
    if not document:
        raise not_found("Document")
    stuck = document.status == "PROCESSING" and jobs.stale(document.started_at)
    if document.status != "FAILED" and not stuck:
        raise conflict("Only failed or stalled documents can be retried")
    other = db.scalar(select(Document.id).where(Document.sha256 == document.sha256,
                                                Document.status != "FAILED",
                                                Document.id != document.id))
    if other:
        raise conflict("The same file was uploaded again and is already active")
    document.status, document.error = "QUEUED", None
    audit.record(db, user, "document.retry", "document", document.id)
    db.commit()
    return document


def set_type(db: Session, user: User, document_id: str, doc_type: str) -> Document:
    if doc_type not in DOC_TYPES:
        raise invalid(f"document type must be one of {DOC_TYPES}")
    document = db.scalar(select(Document).where(Document.id == document_id).with_for_update())
    if not document:
        raise not_found("Document")
    if document.status != "NEEDS_CLASSIFICATION":
        raise conflict("The document type can only be chosen while classification is pending")
    document.doc_type, document.status = doc_type, "EXTRACTED"
    for trade in db.scalars(select(Trade).where(Trade.document_id == document_id)):
        if doc_type == SUPPORTING:
            db.delete(trade)
        else:
            trade.direction = DIRECTION[doc_type]
    audit.record(db, user, "document.classify", "document", document.id, doc_type=doc_type)
    db.commit()
    return document


def canonical_values(trade: Trade) -> dict:
    values = {}
    for name in FIELDS:
        value = getattr(trade, name)
        if value is not None and name in DECIMAL_FIELDS:
            value = format(value.normalize(), "f")
        values[name] = None if value is None else str(value)
    return values
