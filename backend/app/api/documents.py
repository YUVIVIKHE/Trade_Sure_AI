from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.errors import AppError, not_found
from ..models import Document, ProcessingJob, Trade, TradeCorrection, User
from ..schemas import DocumentType, TradeReview
from ..services import audit, documents, trades
from ..services.storage import storage
from ..workers.celery_app import enqueue, process_document
from .deps import Page, require
from .serialize import names, row

router = APIRouter(tags=["Documents and trades"])
MEDIA = {"pdf": "application/pdf", "csv": "text/csv", "xls": "application/vnd.ms-excel",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def _document(db: Session, document_id: str) -> Document:
    document = db.get(Document, document_id)
    if not document:
        raise not_found("Document")
    return document


def _queue(db: Session, document: Document) -> None:
    if not enqueue(process_document, document.id):
        documents.give_up(db, document.id, "The processing queue is unavailable. Retry later.")
    db.refresh(document)


@router.post("/documents/upload", status_code=201)
def upload(file: UploadFile = File(...), doc_type: str | None = Form(default=None),
           user: User = Depends(require("documents:write")), db: Session = Depends(get_db)):
    data = file.file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    document = documents.create(db, user, file.filename, data, doc_type or None)
    _queue(db, document)
    return row(document, "storage_key")


@router.get("/documents")
def list_documents(status: str | None = None, doc_type: str | None = None, search: str = "",
                   page: Page = Depends(), user=Depends(require("documents:read")),
                   db: Session = Depends(get_db)):
    query = select(Document).order_by(Document.uploaded_at.desc())
    if status:
        query = query.where(Document.status == status)
    if doc_type:
        query = query.where(Document.doc_type == doc_type)
    if search:
        query = query.where(Document.filename.icontains(search, autoescape=True))
    people = names(db)
    return page.of(db, query, lambda d: {**row(d, "storage_key"),
                                         "uploaded_by_name": people.get(d.uploaded_by)})


@router.get("/documents/{document_id}")
def get_document(document_id: str, user=Depends(require("documents:read")),
                 db: Session = Depends(get_db)):
    document = _document(db, document_id)
    jobs = db.scalars(select(ProcessingJob).where(ProcessingJob.document_id == document_id)
                      .order_by(ProcessingJob.at)).all()
    records = db.scalars(select(Trade).where(Trade.document_id == document_id)
                         .order_by(Trade.page, Trade.row_no)).all()
    return {**row(document, "storage_key"), "stages": [row(j) for j in jobs],
            "trades": [row(t) for t in records]}


@router.get("/documents/{document_id}/download")
def download(document_id: str, inline: bool = False, user=Depends(require("documents:read")),
             db: Session = Depends(get_db)):
    document = _document(db, document_id)
    try:
        data = storage().get(document.storage_key)
    except Exception as exc:
        raise AppError(503, "STORAGE_UNAVAILABLE", "The original file could not be read") from exc
    audit.record(db, user, "document.download", "document", document.id)
    db.commit()
    how = "inline" if inline and document.extension == "pdf" else "attachment"
    return Response(data, media_type=MEDIA[document.extension], headers={
        "Content-Disposition": f"{how}; filename*=UTF-8''{quote(document.filename)}"})


@router.post("/documents/{document_id}/process")
def process(document_id: str, user=Depends(require("documents:write")),
            db: Session = Depends(get_db)):
    """Re-queues a document that is still waiting (for example after a lost worker)."""
    document = _document(db, document_id)
    if document.status == "QUEUED":
        _queue(db, document)
    return row(document, "storage_key")


@router.post("/documents/{document_id}/retry")
def retry(document_id: str, user=Depends(require("documents:write")), db: Session = Depends(get_db)):
    document = documents.retry(db, user, document_id)
    _queue(db, document)
    return row(document, "storage_key")


@router.patch("/documents/{document_id}/type")
def set_type(document_id: str, body: DocumentType, user=Depends(require("documents:write")),
             db: Session = Depends(get_db)):
    return row(documents.set_type(db, user, document_id, body.doc_type), "storage_key")


def _list_trades(direction: str, search: str, validation: str | None, document_id: str | None,
                 page: Page, db: Session):
    query = select(Trade).where(Trade.direction == direction).order_by(
        Trade.processed_at.desc(), Trade.page, Trade.row_no)
    if search:
        query = query.where(Trade.trade_ref.icontains(search, autoescape=True)
                            | Trade.stock.icontains(search, autoescape=True)
                            | Trade.isin.icontains(search, autoescape=True))
    if validation:
        query = query.where(Trade.validation_status == validation)
    if document_id:
        query = query.where(Trade.document_id == document_id)
    return page.of(db, query, lambda t: {**row(t), "source_file": t.document.filename})


@router.get("/trades/inbound")
def inbound(search: str = "", validation: str | None = None, document_id: str | None = None,
            page: Page = Depends(), user=Depends(require("documents:read")),
            db: Session = Depends(get_db)):
    return _list_trades("INBOUND", search, validation, document_id, page, db)


@router.get("/trades/outbound")
def outbound(search: str = "", validation: str | None = None, document_id: str | None = None,
             page: Page = Depends(), user=Depends(require("documents:read")),
             db: Session = Depends(get_db)):
    return _list_trades("OUTBOUND", search, validation, document_id, page, db)


@router.get("/trades/{trade_id}")
def get_trade(trade_id: str, user=Depends(require("documents:read")), db: Session = Depends(get_db)):
    trade = db.get(Trade, trade_id)
    if not trade:
        raise not_found("Trade")
    history = db.scalars(select(TradeCorrection).where(TradeCorrection.trade_id == trade_id)
                         .order_by(TradeCorrection.created_at)).all()
    people = names(db)
    return {**row(trade), "source_file": trade.document.filename,
            "locked": trade.validation_status == "VALID" and trades.used_in_reconciliation(db, trade_id),
            "corrections": [{**row(c), "user_name": people.get(c.user_id)} for c in history]}


@router.post("/trades/{trade_id}/review")
def review(trade_id: str, body: TradeReview, user=Depends(require("trades:correct")),
           db: Session = Depends(get_db)):
    return row(trades.review(db, user, trade_id, body.changes, body.reason))
