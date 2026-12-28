"""Phase 18 API: Bulk import batch jobs, stale recovery, and historical intelligence."""
from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.errors import not_found
from ..models import BulkImportJob, User
from ..services import batch_jobs, history
from ..workers.celery_app import enqueue, run_bulk_import_job_task
from .deps import Page, require
from .serialize import row

router = APIRouter(tags=["Batch jobs and historical intelligence"])


def _safe_job(job: BulkImportJob) -> dict:
    data = row(job)
    data["items"] = [{k: v for k, v in item.items() if k != "storage_key"}
                     for item in (data.get("items") or [])]
    return data


def _enqueue_job(db: Session, job: BulkImportJob) -> None:
    if not enqueue(run_bulk_import_job_task, job.id):
        job.status = "FAILED"
        job.error = "The processing queue is unavailable. Retry later."
        db.commit()
    db.refresh(job)


@router.post("/batches/bulk-import", status_code=201)
def bulk_import(files: list[UploadFile] = File(...),
                name: str = Form("Bulk import", max_length=120),
                doc_type: str | None = Form(default=None),
                auto_reconcile: bool = Form(False),
                matching_mode: str = Form("STANDARD"),
                idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=60),
                user: User = Depends(require("documents:write")),
                db: Session = Depends(get_db)):
    limit = get_settings().max_upload_mb * 1024 * 1024
    prepared = []
    for f in files:
        raw = f.file.read(limit + 1)
        prepared.append((f.filename or "upload", raw, doc_type or None))
    job, created = batch_jobs.create_job(
        db, user, prepared, name=name, auto_reconcile=auto_reconcile,
        matching_mode=matching_mode.upper(), idempotency_key=idempotency_key,
    )
    if created:
        _enqueue_job(db, job)
    return _safe_job(job)


@router.get("/batches/jobs")
def list_jobs(status: str | None = None, page: Page = Depends(),
              user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    query = select(BulkImportJob).order_by(BulkImportJob.created_at.desc())
    if status:
        query = query.where(BulkImportJob.status == status.upper())
    return page.of(db, query, _safe_job)


@router.post("/batches/jobs/recover-stale")
def recover_stale(user: User = Depends(require("recon:run")), db: Session = Depends(get_db)):
    return batch_jobs.recover_stale_jobs(db, actor=user)


@router.get("/batches/jobs/{job_id}")
def get_job(job_id: str, user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    job = db.get(BulkImportJob, job_id)
    if not job:
        raise not_found("Bulk import job")
    return _safe_job(job)


@router.post("/batches/jobs/{job_id}/retry")
def retry_job(job_id: str, user: User = Depends(require("recon:run")), db: Session = Depends(get_db)):
    job = batch_jobs.retry_job(db, user, job_id)
    _enqueue_job(db, job)
    return _safe_job(job)


@router.post("/batches/jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: User = Depends(require("recon:run")), db: Session = Depends(get_db)):
    return _safe_job(batch_jobs.cancel_job(db, user, job_id))


# --- Historical intelligence ---

@router.get("/intelligence/brokers")
def broker_analytics(days: int = 90, broker: str | None = None,
                     user=Depends(require("reports:read")), db: Session = Depends(get_db)):
    days = max(1, min(days, 3650))
    return {"window_days": days, "items": history.broker_metrics(db, days=days, broker=broker)}


@router.get("/intelligence/summary")
def intelligence_summary(days: int = 90, user=Depends(require("reports:read")),
                         db: Session = Depends(get_db)):
    days = max(1, min(days, 3650))
    return history.summary(db, days=days)


@router.get("/intelligence/cases/{case_id}/similar-resolutions")
def similar_resolutions(case_id: str, limit: int = 5,
                        user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    limit = max(1, min(limit, 20))
    return history.similar_resolutions(db, case_id=case_id, limit=limit)
