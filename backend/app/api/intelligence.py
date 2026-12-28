"""Phase 16 API: Settlement calendars, versioned SSIs, readiness & explainable risk."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import not_found
from ..models import Result, SettlementCalendar, SettlementInstruction
from ..schemas import (Decision, RiskConfigUpdate, SettlementAssessRequest,
                       SettlementCalendarCreate, SettlementInstructionCreate)
from ..services import risk, settlement
from .deps import Page, require
from .serialize import row

router = APIRouter(tags=["Settlement and risk intelligence"])


# --- Settlement calendars ---

@router.get("/settlement/calendars")
def list_calendars(market: str | None = None, currency: str | None = None,
                   status: str | None = None, user=Depends(require("exceptions:read")),
                   db: Session = Depends(get_db)):
    query = select(SettlementCalendar).order_by(
        SettlementCalendar.market, SettlementCalendar.currency, SettlementCalendar.version.desc())
    if market:
        query = query.where(SettlementCalendar.market == market.upper())
    if currency:
        query = query.where(SettlementCalendar.currency == currency.upper())
    if status:
        query = query.where(SettlementCalendar.status == status.upper())
    return [row(c) for c in db.scalars(query).all()]


@router.post("/settlement/calendars", status_code=201)
def create_calendar(body: SettlementCalendarCreate,
                    user=Depends(require("brokers:manage")), db: Session = Depends(get_db)):
    return row(settlement.create_calendar(db, user, **body.model_dump()))


@router.post("/settlement/calendars/{calendar_id}/approve")
def approve_calendar(calendar_id: str, body: Decision,
                     user=Depends(require("approvals:decide")), db: Session = Depends(get_db)):
    return row(settlement.approve_calendar(db, user, calendar_id, body.comment))


@router.post("/settlement/calendars/{calendar_id}/archive")
def archive_calendar(calendar_id: str, user=Depends(require("brokers:manage")),
                     db: Session = Depends(get_db)):
    return row(settlement.archive_calendar(db, user, calendar_id))


# --- Standing Settlement Instructions (SSI) ---

@router.get("/settlement/instructions")
def list_ssis(counterparty: str | None = None, currency: str | None = None,
              market: str | None = None, status: str | None = None,
              user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    query = select(SettlementInstruction).order_by(
        SettlementInstruction.counterparty, SettlementInstruction.currency,
        SettlementInstruction.version.desc())
    if counterparty:
        query = query.where(SettlementInstruction.counterparty.icontains(counterparty, autoescape=True))
    if currency:
        query = query.where(SettlementInstruction.currency == currency.upper())
    if market:
        query = query.where(SettlementInstruction.market == market.upper())
    if status:
        query = query.where(SettlementInstruction.status == status.upper())
    return [row(s) for s in db.scalars(query).all()]


@router.post("/settlement/instructions", status_code=201)
def create_ssi(body: SettlementInstructionCreate,
               user=Depends(require("brokers:manage")), db: Session = Depends(get_db)):
    return row(settlement.create_ssi(db, user, **body.model_dump()))


@router.post("/settlement/instructions/{ssi_id}/approve")
def approve_ssi(ssi_id: str, body: Decision,
                user=Depends(require("approvals:decide")), db: Session = Depends(get_db)):
    return row(settlement.approve_ssi(db, user, ssi_id, body.comment))


@router.post("/settlement/instructions/{ssi_id}/archive")
def archive_ssi(ssi_id: str, status: str = "ARCHIVED",
                user=Depends(require("brokers:manage")), db: Session = Depends(get_db)):
    return row(settlement.archive_ssi(db, user, ssi_id, status.upper()))


# --- Settlement assessments ---

@router.post("/settlement/results/{result_id}/assess", status_code=201)
def assess_settlement(result_id: str, body: SettlementAssessRequest | None = None,
                      user=Depends(require("recon:run")), db: Session = Depends(get_db)):
    req = body or SettlementAssessRequest()
    return settlement.assess_result(
        db, result_id, user=user, market=req.market, broker_ssi=req.broker_ssi,
        actual_settlement_status=req.actual_settlement_status, persist=True,
    )


@router.get("/settlement/results/{result_id}")
def get_settlement_assessment(result_id: str, user=Depends(require("exceptions:read")),
                              db: Session = Depends(get_db)):
    if not db.get(Result, result_id):
        raise not_found("Reconciliation result")
    hist = settlement.history(db, result_id)
    latest = hist[0] if hist else settlement.assess_result(db, result_id, persist=False)
    return {"latest": latest, "history": hist}


@router.get("/settlement/summary")
def settlement_summary(batch_id: str | None = None, user=Depends(require("reports:read")),
                       db: Session = Depends(get_db)):
    return settlement.summary(db, batch_id)


# --- Explainable risk scoring ---

@router.get("/risk/config")
def get_risk_config(user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    cfg = risk.active_config(db)
    db.commit()
    return row(cfg)


@router.put("/risk/config")
def update_risk_config(body: RiskConfigUpdate, user=Depends(require("rules:manage")),
                       db: Session = Depends(get_db)):
    return row(risk.save_config(db, user, body.config, body.note))


@router.post("/risk/results/{result_id}/assess", status_code=201)
def assess_risk(result_id: str, user=Depends(require("recon:run")),
                db: Session = Depends(get_db)):
    return risk.assess_result(db, result_id, user=user, persist=True)


@router.get("/risk/results/{result_id}")
def get_risk_assessment(result_id: str, user=Depends(require("exceptions:read")),
                        db: Session = Depends(get_db)):
    if not db.get(Result, result_id):
        raise not_found("Reconciliation result")
    hist = risk.history(db, result_id)
    latest = hist[0] if hist else risk.assess_result(db, result_id, persist=False)
    return {"latest": latest, "history": hist}


@router.get("/risk/summary")
def risk_summary(batch_id: str | None = None, user=Depends(require("reports:read")),
                 db: Session = Depends(get_db)):
    return risk.summary(db, batch_id)


@router.get("/risk/cases")
def risk_queue(batch_id: str | None = None, band: str | None = None, page: Page = Depends(),
               user=Depends(require("exceptions:read")), db: Session = Depends(get_db)):
    from ..models import RiskAssessment
    items = []
    seen = set()
    for ra in db.scalars(select(RiskAssessment).order_by(
        RiskAssessment.result_id, RiskAssessment.version.desc()
    )).all():
        if ra.result_id in seen:
            continue
        seen.add(ra.result_id)
        res = db.get(Result, ra.result_id)
        if not res or (batch_id and res.batch_id != batch_id):
            continue
        if band and ra.band != band.upper():
            continue
        items.append({**risk.serialize_assessment(ra), "trade_ref": res.trade_ref,
                      "counterparty": res.counterparty, "result_status": res.status})
    items.sort(key=lambda x: (-x["score"], x["trade_ref"]))
    start = (page.page - 1) * page.size
    return {"items": items[start:start + page.size], "total": len(items),
            "page": page.page, "page_size": page.size}
