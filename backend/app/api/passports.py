"""Authorized Evidence Passport projection, snapshots, integrity checks and exports."""
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import forbidden, not_found
from ..models import Batch, Case, EvidencePassportSnapshot, Result, User
from ..services import audit, evidence_passport
from ..services.activity import emit
from .deps import Page, current_user, permissions_of, require

router = APIRouter(tags=["Evidence Passports"])


def _require_passport_access(db: Session, user: User, *, export: bool = False) -> None:
    permissions = permissions_of(db, user)
    required = {"exceptions:read", "documents:read"}
    if export:
        required.add("reports:export")
    if not required.issubset(permissions):
        raise forbidden()


@router.get("/passports")
def list_passports(search: str = "", page: Page = Depends(),
                   user: User = Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    _require_passport_access(db, user)
    query = select(Result).join(Batch, Batch.id == Result.batch_id).order_by(
        Batch.created_at.desc(), Result.position, Result.id)
    if search.strip():
        query = query.where(Result.trade_ref.icontains(search.strip(), autoescape=True))

    def serialize(result: Result) -> dict:
        case = db.scalar(select(Case).where(Case.result_id == result.id))
        snapshots = db.scalar(select(EvidencePassportSnapshot.version).where(
            EvidencePassportSnapshot.result_id == result.id).order_by(
                EvidencePassportSnapshot.version.desc()).limit(1)) or 0
        return {"passport_id": f"TP-{result.id}", "result_id": result.id,
                "case_id": case.id if case else None, "trade_id": result.trade_ref,
                "security": result.stock, "isin": (result.broker_snapshot or {}).get("isin") or
                (result.bank_snapshot or {}).get("isin"), "currency": result.exposure_currency,
                "reconciliation_status": result.status, "workflow_status": case.status if case else None,
                "final_outcome": evidence_passport._outcome(result, case),
                "exposure": str(result.exposure) if result.exposure is not None else None,
                "snapshot_count": snapshots,
                "created_at": db.get(Batch, result.batch_id).created_at.isoformat()}
    return page.of(db, query, serialize)


@router.get("/passports/{result_id}")
def get_passport(result_id: str, user: User = Depends(require("exceptions:read")),
                 db: Session = Depends(get_db)):
    _require_passport_access(db, user)
    return evidence_passport.build(db, result_id)


@router.get("/passports/{result_id}/snapshots")
def list_snapshots(result_id: str, user: User = Depends(require("exceptions:read")),
                   db: Session = Depends(get_db)):
    _require_passport_access(db, user)
    if not db.get(Result, result_id):
        raise not_found("Reconciliation result")
    rows = db.scalars(select(EvidencePassportSnapshot).where(
        EvidencePassportSnapshot.result_id == result_id).order_by(
            EvidencePassportSnapshot.version.desc())).all()
    return {"items": [evidence_passport.snapshot_dict(item) for item in rows], "total": len(rows)}


@router.get("/passports/{result_id}/snapshots/{snapshot_id}")
def get_snapshot(result_id: str, snapshot_id: str, user: User = Depends(require("exceptions:read")),
                 db: Session = Depends(get_db)):
    _require_passport_access(db, user)
    snapshot = db.get(EvidencePassportSnapshot, snapshot_id)
    if not snapshot or snapshot.result_id != result_id:
        raise not_found("Evidence Passport snapshot")
    return evidence_passport.snapshot_dict(snapshot)


@router.post("/passports/{result_id}/snapshots", status_code=201)
def create_snapshot(result_id: str, user: User = Depends(require("reports:export")),
                    db: Session = Depends(get_db)):
    _require_passport_access(db, user, export=True)
    return evidence_passport.snapshot_dict(evidence_passport.finalize(db, user, result_id))


@router.post("/passports/{result_id}/integrity-check")
def integrity_check(result_id: str, user: User = Depends(require("exceptions:read")),
                    db: Session = Depends(get_db)):
    _require_passport_access(db, user)
    return evidence_passport.verify(db, user, result_id)


@router.get("/passports/{result_id}/export")
def export_passport(result_id: str, format: str = Query("pdf", pattern="^(pdf|json|csv)$"),
                    user: User = Depends(require("reports:export")), db: Session = Depends(get_db)):
    _require_passport_access(db, user, export=True)
    passport = evidence_passport.build(db, result_id)
    data, media, filename = evidence_passport.export_bytes(passport, format)
    case_id, batch_id = passport["identity"]["case_id"], passport["identity"]["batch_id"]
    audit.record(db, user, "passport.export", "evidence_passport", result_id,
                 format=format, manifest_sha256=passport["evidence_integrity"]["manifest_sha256"])
    emit(db, actor_id=user.id, case_id=case_id, batch_id=batch_id,
         stage="EVIDENCE_PASSPORT", event_type="PASSPORT_REPORT_EXPORTED", status="DONE",
         message=f"Authorized Evidence Passport exported as {format.upper()}",
         dedup_key=f"passport:{result_id}:export:{evidence_passport.uid()}",
         related_type="evidence_passport", related_id=result_id,
         details={"format": format,
                  "manifest_sha256": passport["evidence_integrity"]["manifest_sha256"]})
    db.commit()
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
