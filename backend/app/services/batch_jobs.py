"""Phase 18: Persistent bulk import & reconciliation job orchestration with safe recovery."""
from __future__ import annotations

import hashlib
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, conflict, invalid, not_found
from ..models import Batch, BulkImportJob, Document, User, now, uid
from . import activity, audit, documents, jobs, reconciliation
from .storage import storage

log = logging.getLogger(__name__)


def create_job(db: Session, user: User, files: list[tuple[str, bytes, str | None]], *,
               name: str = "Bulk import", auto_reconcile: bool = False,
               matching_mode: str = "STANDARD",
               idempotency_key: str | None = None) -> tuple[BulkImportJob, bool]:
    if not files:
        raise invalid("Upload at least one file for bulk import")
    if len(files) > 50:
        raise invalid("Bulk imports are capped at 50 files per job")
    if matching_mode not in ("STANDARD", "GROUPED"):
        raise invalid("matching_mode must be STANDARD or GROUPED")
    scoped_key = f"{user.id}:{idempotency_key}" if idempotency_key else None
    if scoped_key:
        existing = db.scalar(select(BulkImportJob).where(BulkImportJob.idempotency_key == scoped_key))
        if existing:
            return existing, False

    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    job_id = uid()
    items: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    dup_count = 0
    for idx, (filename, data, declared_type) in enumerate(files):
        safe_name = documents.safe_filename(filename)
        ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
        if not data or len(data) > max_bytes:
            items.append({
                "index": idx, "filename": safe_name, "declared_type": declared_type,
                "sha256": None, "storage_key": None, "document_id": None,
                "status": "FAILED", "error": f"File must be non-empty and <= {get_settings().max_upload_mb} MB",
            })
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen_hashes:
            dup_count += 1
            items.append({
                "index": idx, "filename": safe_name, "declared_type": declared_type,
                "sha256": digest, "storage_key": None, "document_id": None,
                "status": "DUPLICATE", "error": "Duplicate file within the same bulk upload",
            })
            continue
        seen_hashes.add(digest)
        staging_key = f"bulk_staging/{job_id}/{idx}.{ext or 'bin'}"
        storage().put(staging_key, data)
        items.append({
            "index": idx, "filename": safe_name, "declared_type": declared_type,
            "sha256": digest, "storage_key": staging_key, "document_id": None,
            "status": "QUEUED", "error": None,
        })

    job = BulkImportJob(
        id=job_id, name=name.strip() or "Bulk import", status="QUEUED",
        idempotency_key=scoped_key, total_files=len(items),
        processed_files=sum(1 for i in items if i["status"] != "QUEUED"),
        succeeded_files=0,
        failed_files=sum(1 for i in items if i["status"] == "FAILED"),
        duplicate_files=dup_count,
        items=items, auto_reconcile=auto_reconcile, matching_mode=matching_mode,
        attempts=0, max_attempts=3, progress_pct=0,
        created_by=user.id, created_at=now(), updated_at=now(),
    )
    db.add(job)
    db.flush()
    activity.emit(db, actor_id=user.id, stage="BULK_IMPORT",
                  event_type="BULK_JOB_QUEUED", status="QUEUED",
                  message=f"Bulk import job queued ({len(items)} file(s))",
                  dedup_key=f"bulk-job:{job.id}:queued",
                  related_type="bulk_import_job", related_id=job.id,
                  details={"total_files": len(items), "matching_mode": matching_mode})
    audit.record(db, user, "bulk_import.create", "bulk_import_job", job.id,
                 total_files=len(items), auto_reconcile=auto_reconcile,
                 matching_mode=matching_mode)
    db.commit()
    return job, True


def run_job(db: Session, job_id: str) -> None:
    """Process staged files idempotently, tracking per-file outcomes and optional batch launch."""
    job = db.scalar(select(BulkImportJob).where(BulkImportJob.id == job_id).with_for_update())
    if not job or job.status not in ("QUEUED",):
        db.rollback()
        return
    job.status = "RUNNING"
    job.attempts += 1
    job.started_at = now()
    job.error = None
    db.commit()

    user = db.get(User, job.created_by)
    updated: list[dict[str, Any]] = []
    inbound_ids: list[str] = []
    outbound_ids: list[str] = []
    succeeded = failed = duplicates = processed = 0
    total = max(1, job.total_files)

    for entry in list(job.items or []):
        if entry["status"] == "IMPORTED" and entry.get("document_id"):
            doc = db.get(Document, entry["document_id"])
            if doc:
                if doc.status == "EXTRACTED" and doc.doc_type == "BROKER_CONFIRMATION":
                    inbound_ids.append(doc.id)
                elif doc.status == "EXTRACTED" and doc.doc_type == "BANK_RECORD":
                    outbound_ids.append(doc.id)
                succeeded += 1
                processed += 1
                updated.append(entry)
                continue
        if entry["status"] in ("DUPLICATE", "FAILED") and not entry.get("storage_key"):
            if entry["status"] == "DUPLICATE":
                duplicates += 1
            else:
                failed += 1
            processed += 1
            updated.append(entry)
            continue
        if entry["status"] != "QUEUED":
            processed += 1
            updated.append(entry)
            continue

        item = dict(entry)
        try:
            data = storage().get(item["storage_key"])
            existing_doc = db.scalar(select(Document).where(
                Document.sha256 == item["sha256"], Document.status != "FAILED"))
            if existing_doc:
                item["status"] = "DUPLICATE"
                item["document_id"] = existing_doc.id
                item["error"] = f"Already uploaded as '{existing_doc.filename}'"
                duplicates += 1
            else:
                doc = documents.create(db, user, item["filename"], data, item.get("declared_type"))
                documents.process(db, doc.id)
                db.refresh(doc)
                item["document_id"] = doc.id
                if doc.status == "FAILED":
                    item["status"] = "FAILED"
                    item["error"] = doc.error or "Extraction failed"
                    failed += 1
                else:
                    item["status"] = "IMPORTED"
                    item["error"] = None
                    succeeded += 1
                    if doc.status == "EXTRACTED" and doc.doc_type == "BROKER_CONFIRMATION":
                        inbound_ids.append(doc.id)
                    elif doc.status == "EXTRACTED" and doc.doc_type == "BANK_RECORD":
                        outbound_ids.append(doc.id)
            try:
                storage().delete(item["storage_key"])
            except Exception:
                pass
            item["storage_key"] = None
        except AppError as exc:
            if exc.code == "DUPLICATE_UPLOAD":
                item["status"] = "DUPLICATE"
                item["error"] = exc.message
                duplicates += 1
            else:
                item["status"] = "FAILED"
                item["error"] = exc.message
                failed += 1
        except Exception as exc:
            log.warning("bulk import file failed: %s", type(exc).__name__)
            item["status"] = "FAILED"
            item["error"] = f"Unexpected error ({type(exc).__name__})"
            failed += 1
        processed += 1
        updated.append(item)
        job = db.get(BulkImportJob, job_id)
        job.items = updated
        job.processed_files = processed
        job.succeeded_files = succeeded
        job.failed_files = failed
        job.duplicate_files = duplicates
        job.progress_pct = min(90 if job.auto_reconcile else 100, int((processed / total) * 100))
        db.commit()

    job = db.scalar(select(BulkImportJob).where(BulkImportJob.id == job_id).with_for_update())
    if job.status == "CANCELLED":
        db.commit()
        return

    if job.auto_reconcile and inbound_ids and outbound_ids and not job.batch_id:
        try:
            batch, created = reconciliation.create_batch(
                db, user, f"{job.name} (Batch)", inbound_ids, outbound_ids,
                key=f"bulk:{job.id}", matching_mode=job.matching_mode,
            )
            job.batch_id = batch.id
            if created:
                reconciliation.run(db, batch.id)
        except AppError as exc:
            job.error = f"Auto-reconcile skipped: {exc.message}"
    elif job.auto_reconcile and (not inbound_ids or not outbound_ids):
        job.error = "Auto-reconcile requires at least one extracted broker and one bank document."

    if failed > 0 and succeeded > 0:
        job.status = "PARTIAL_FAILED"
    elif failed > 0 and succeeded == 0:
        job.status = "FAILED"
    else:
        job.status = "COMPLETED"
    job.progress_pct = 100
    job.completed_at = now()
    activity.emit(db, actor_id=user.id if user else None, batch_id=job.batch_id,
                  stage="BULK_IMPORT",
                  event_type=f"BULK_JOB_{job.status}",
                  status="DONE" if job.status == "COMPLETED" else "NEEDS_REVIEW" if job.status == "PARTIAL_FAILED" else "FAILED",
                  message=f"Bulk import {job.status.lower()}: {succeeded} imported, {duplicates} duplicate, {failed} failed",
                  dedup_key=f"bulk-job:{job.id}:attempt:{job.attempts}:done",
                  related_type="bulk_import_job", related_id=job.id)
    audit.record(db, user, "bulk_import.completed", "bulk_import_job", job.id,
                 status=job.status, succeeded=succeeded, failed=failed, duplicates=duplicates,
                 batch_id=job.batch_id)
    db.commit()


def retry_job(db: Session, user: User, job_id: str) -> BulkImportJob:
    job = db.scalar(select(BulkImportJob).where(BulkImportJob.id == job_id).with_for_update())
    if not job:
        raise not_found("Bulk import job")
    stuck = job.status == "RUNNING" and jobs.stale(job.started_at)
    if job.status not in ("FAILED", "PARTIAL_FAILED", "QUEUED") and not stuck:
        raise conflict("Only failed, partial-failed, queued, or stuck jobs can be retried")
    if job.attempts >= job.max_attempts:
        raise conflict("Retry limit exhausted for this bulk import job")
    job.status = "QUEUED"
    job.error = None
    audit.record(db, user, "bulk_import.retry", "bulk_import_job", job.id, attempts=job.attempts)
    db.commit()
    return job


def cancel_job(db: Session, user: User, job_id: str) -> BulkImportJob:
    job = db.scalar(select(BulkImportJob).where(BulkImportJob.id == job_id).with_for_update())
    if not job:
        raise not_found("Bulk import job")
    if job.status not in ("QUEUED", "RUNNING"):
        raise conflict("Only queued or running bulk import jobs can be cancelled")
    job.status = "CANCELLED"
    job.completed_at = now()
    for item in (job.items or []):
        if item.get("storage_key"):
            try:
                storage().delete(item["storage_key"])
            except Exception:
                pass
            item["storage_key"] = None
    audit.record(db, user, "bulk_import.cancel", "bulk_import_job", job.id)
    db.commit()
    return job


def recover_stale_jobs(db: Session, *, actor: User | None = None) -> dict:
    """Safely move stale RUNNING documents, batches, and bulk jobs back to QUEUED/FAILED."""
    recovered = {"documents": 0, "batches": 0, "bulk_jobs": 0}
    for doc in db.scalars(select(Document).where(Document.status == "PROCESSING")):
        if jobs.stale(doc.started_at):
            doc.status = "FAILED" if doc.attempts >= 3 else "QUEUED"
            doc.error = "Recovered from stalled worker"
            recovered["documents"] += 1
    for batch in db.scalars(select(Batch).where(Batch.status == "RUNNING")):
        if jobs.stale(batch.started_at):
            batch.status = "FAILED" if batch.attempts >= batch.max_attempts else "QUEUED"
            batch.error = "Recovered from stalled worker"
            recovered["batches"] += 1
    for job in db.scalars(select(BulkImportJob).where(BulkImportJob.status == "RUNNING")):
        if jobs.stale(job.started_at):
            job.status = "FAILED" if job.attempts >= job.max_attempts else "QUEUED"
            job.error = "Recovered from stalled worker"
            recovered["bulk_jobs"] += 1
    if any(recovered.values()):
        audit.record(db, actor, "jobs.recover_stale", "system", None, **recovered)
    db.commit()
    return recovered
