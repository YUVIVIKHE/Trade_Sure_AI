from collections import Counter
from datetime import date

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import case as sql_case
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import invalid, not_found
from ..models import Batch, Case, Result, uid
from ..schemas import BatchCreate
from ..services import activity, audit, reconciliation, reports
from ..workers.celery_app import enqueue, run_batch
from .deps import Page, require
from .serialize import names, row

router = APIRouter(tags=["Reconciliation and reports"])


def _batch(db: Session, batch_id: str | None) -> Batch:
    batch = db.get(Batch, batch_id) if batch_id else reconciliation.latest_completed(db)
    if not batch:
        raise not_found("Reconciliation batch")
    return batch


def _queue(db: Session, batch: Batch) -> None:
    if not enqueue(run_batch, batch.id):
        batch.status, batch.error = "FAILED", "The processing queue is unavailable. Retry later."
        activity.transition(db, f"batch:{batch.id}:queued", "FAILED", batch.error)
        activity.emit(db, batch_id=batch.id, actor_id=batch.created_by, stage="MATCHING",
                      event_type="BATCH_FAILED", status="FAILED", message=batch.error,
                      dedup_key=f"batch:{batch.id}:queue-failed", related_type="batch",
                      related_id=batch.id)
        db.commit()
    db.refresh(batch)


class Filters:
    def __init__(self, status: str | None = None, priority: str | None = None, search: str = "",
                 broker: str | None = None, date_from: date | None = None,
                 date_to: date | None = None, exceptions_only: bool = False,
                 sort: str = "position", order: str = "asc"):
        self.status, self.priority, self.search, self.broker = status, priority, search, broker
        self.date_from, self.date_to, self.exceptions_only = date_from, date_to, exceptions_only
        self.sort, self.order = sort, order

    def apply(self, query):
        if self.status:
            query = query.where(Result.status == self.status)
        if self.priority:
            query = query.where(Result.priority == self.priority)
        if self.search:
            query = query.where(Result.trade_ref.icontains(self.search, autoescape=True)
                                | Result.stock.icontains(self.search, autoescape=True))
        if self.broker:
            query = query.where(Result.counterparty == self.broker)
        if self.date_from:
            query = query.where(Result.trade_date >= self.date_from)
        if self.date_to:
            query = query.where(Result.trade_date <= self.date_to)
        if self.exceptions_only:
            query = query.where(Result.status != "MATCHED")
        priority_rank = sql_case((Result.priority == "HIGH", 3), (Result.priority == "MEDIUM", 2),
                                 (Result.priority == "LOW", 1), else_=0)
        columns = {"position": Result.position, "trade_ref": Result.trade_ref,
                   "stock": Result.stock, "status": Result.status, "priority": priority_rank,
                   "exposure": Result.exposure, "risk_score": Result.risk_score,
                   "trade_date": Result.trade_date}
        if self.sort not in columns:
            raise invalid(f"sort must be one of {list(columns)}")
        column = columns[self.sort]
        ordered = column.desc() if self.order == "desc" else column.asc()
        return query.order_by(ordered.nulls_last(), Result.position)


def result_dict(r: Result, case: Case | None = None) -> dict:
    verification = (case.reverification or {}) if case else {}
    return {**row(r), "case_id": case.id if case else None,
            "case_status": case.status if case else None,
            "workflow_status": case.status if case else ("RECONCILED" if r.status == "MATCHED" else "OPEN"),
            "latest_verified_exposure": verification.get("exposure"),
            "latest_verification_status": verification.get("state")}


def _with_cases(db: Session, items: list[dict]) -> list[dict]:
    cases = {c.result_id: c for c in db.scalars(
        select(Case).where(Case.result_id.in_([i["id"] for i in items])))}
    for item in items:
        case = cases.get(item["id"])
        verification = (case.reverification or {}) if case else {}
        item["case_id"], item["case_status"] = (case.id, case.status) if case else (None, None)
        item["workflow_status"] = case.status if case else (
            "RECONCILED" if item["status"] == "MATCHED" else "OPEN")
        item["latest_verified_exposure"] = verification.get("exposure")
        item["latest_verification_status"] = verification.get("state")
    return items


@router.post("/reconciliation/batches", status_code=201)
def create(body: BatchCreate, response: Response, user=Depends(require("recon:run")),
           idempotency_key: str | None = Header(default=None, max_length=40),
           db: Session = Depends(get_db)):
    batch, created = reconciliation.create_batch(db, user, body.name, body.inbound_document_ids,
                                                 body.outbound_document_ids, idempotency_key,
                                                 matching_mode=body.matching_mode)
    if created:
        _queue(db, batch)
    else:
        response.status_code = 200
    return row(batch)


@router.get("/reconciliation/batches")
def batches(page: Page = Depends(), user=Depends(require("exceptions:read")),
            db: Session = Depends(get_db)):
    people = names(db)
    return page.of(db, select(Batch).order_by(Batch.created_at.desc()),
                   lambda b: {**row(b, "rule_snapshot"), "created_by_name": people.get(b.created_by)})


@router.get("/reconciliation/batches/{batch_id}")
def get_batch(batch_id: str, user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    return row(_batch(db, batch_id))


@router.get("/reconciliation/batches/{batch_id}/results")
def results(batch_id: str, filters: Filters = Depends(), page: Page = Depends(),
            user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    _batch(db, batch_id)
    out = page.of(db, filters.apply(select(Result).where(Result.batch_id == batch_id)), result_dict)
    _with_cases(db, out["items"])
    return out


@router.post("/reconciliation/batches/{batch_id}/retry")
def retry(batch_id: str, user=Depends(require("recon:run")), db: Session = Depends(get_db)):
    batch = reconciliation.retry(db, user, batch_id)
    _queue(db, batch)
    return row(batch)


def _filtered(db: Session, batch: Batch, filters: Filters) -> list[Result]:
    return list(db.scalars(filters.apply(select(Result).where(Result.batch_id == batch.id))))


def _insights(db: Session, batch: Batch) -> dict:
    """Which fields differ most, and the largest exposures in one currency (never mixed)."""
    fields = Counter(d["field"] for differences in db.scalars(
        select(Result.differences).where(Result.batch_id == batch.id)) for d in differences)
    currencies = batch.summary["exposure"]
    currency = "INR" if "INR" in currencies else next(iter(currencies), None)
    top = db.scalars(select(Result).where(
        Result.batch_id == batch.id, Result.exposure > 0, Result.exposure_currency == currency)
        .order_by(Result.exposure.desc(), Result.trade_ref).limit(5)).all()
    return {"fields": [{"field": f, "count": n} for f, n in fields.most_common()],
            "top_exposures": [row(r) for r in top]}


@router.get("/reports/summary")
def summary(batch_id: str | None = None, user=Depends(require("reports:read")),
            db: Session = Depends(get_db)):
    """Figures for one batch (latest by default) so re-runs are never double counted."""
    batch = db.get(Batch, batch_id) if batch_id else reconciliation.latest_completed(db)
    trend = db.scalars(select(Batch).where(Batch.status == "COMPLETED")
                       .order_by(Batch.created_at.desc()).limit(12)).all()
    workflow_counts = {}
    if batch:
        for case in db.scalars(select(Case).join(Result).where(Result.batch_id == batch.id)):
            workflow_counts[case.status] = workflow_counts.get(case.status, 0) + 1
    return {
        "batch": row(batch, "rule_snapshot") if batch else None,
        "summary": batch.summary if batch else None,
        "workflow_counts": workflow_counts,
        "insights": _insights(db, batch) if batch and batch.summary else None,
        "trend": [{"batch_id": b.id, "name": b.name, "at": b.created_at.isoformat(),
                   **{k: b.summary["counts"][k] for k in ("MATCHED", "MISMATCH")},
                   "exceptions": b.summary["total_results"] - b.summary["counts"]["MATCHED"]}
                  for b in reversed(trend)],
    }


@router.get("/reports/reconciliation")
def reconciliation_report(batch_id: str | None = None, filters: Filters = Depends(),
                          user=Depends(require("reports:read")), db: Session = Depends(get_db)):
    batch = _batch(db, batch_id)
    items = [result_dict(r) for r in _filtered(db, batch, filters)]
    _with_cases(db, items)
    return {"batch": row(batch), "results": items}


@router.get("/reports/exceptions")
def exception_report(batch_id: str | None = None, filters: Filters = Depends(),
                     user=Depends(require("reports:read")), db: Session = Depends(get_db)):
    batch = _batch(db, batch_id)
    filters.exceptions_only = True
    return {"batch": row(batch),
            "results": _with_cases(db, [result_dict(r) for r in _filtered(db, batch, filters)])}


@router.get("/reports/export")
def export(format: str = "xlsx", batch_id: str | None = None, filters: Filters = Depends(),
           user=Depends(require("reports:export")), db: Session = Depends(get_db)):
    batch = _batch(db, batch_id)
    if batch.status != "COMPLETED":
        raise invalid("Only completed batches can be exported")
    items = _filtered(db, batch, filters)
    cases = {case.result_id: case for case in db.scalars(
        select(Case).where(Case.result_id.in_([item.id for item in items])))}
    title = "Exception report" if filters.exceptions_only else "Reconciliation report"
    if format == "xlsx":
        data, media = reports.xlsx(batch, items, cases), (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    elif format == "csv":
        data, media = reports.csv_bytes(items, cases), "text/csv; charset=utf-8"
    elif format == "pdf":
        data, media = reports.pdf(batch, items, f"{title}: {batch.name}", cases), "application/pdf"
    else:
        raise invalid("format must be xlsx, csv or pdf")
    audit.record(db, user, "report.export", "batch", batch.id, format=format, rows=len(items))
    activity.emit(db, batch_id=batch.id, actor_id=user.id, stage="REPORT",
                  event_type="REPORT_GENERATED", status="DONE",
                  message=f"{title} generated in {format.upper()} format",
                  dedup_key=f"report:{uid()}",
                  related_type="batch", related_id=batch.id,
                  details={"format": format, "row_count": len(items)})
    db.commit()
    name = f"tradesure_{batch.created_at:%Y%m%d_%H%M}.{format}"
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
