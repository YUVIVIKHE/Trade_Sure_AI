"""Phase 16: Explainable, versioned operational risk and priority scoring."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.errors import conflict, invalid, not_found
from ..models import (Approval, Case, Result, RiskAssessment, RiskScoringConfig,
                      SettlementAssessment, User, now, uid)
from . import activity, audit, settlement


class ExposureTier(BaseModel):
    model_config = ConfigDict(extra="forbid")
    threshold: Decimal = Field(ge=0)
    points: int = Field(ge=0, le=50)


class RiskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exposure_tiers: list[ExposureTier] = Field(default_factory=lambda: [
        ExposureTier(threshold=Decimal("0"), points=0),
        ExposureTier(threshold=Decimal("10000"), points=8),
        ExposureTier(threshold=Decimal("50000"), points=18),
        ExposureTier(threshold=Decimal("250000"), points=28),
        ExposureTier(threshold=Decimal("1000000"), points=35),
    ])
    status_points: dict[str, int] = Field(default_factory=lambda: {
        "MATCHED": 0, "DUPLICATE": 8, "MISMATCH": 12,
        "PENDING_REVIEW": 18, "PROCESSING_ERROR": 20,
        "MISSING_IN_BANK": 22, "MISSING_FROM_BROKER": 22,
    })
    high_risk_fields: list[str] = Field(default_factory=lambda: ["isin", "side", "currency"])
    high_risk_field_points: int = Field(default=12, ge=0, le=30)
    non_comparable_currency_points: int = Field(default=15, ge=0, le=30)
    settlement_blocked_points: int = Field(default=18, ge=0, le=40)
    deadline_overdue_points: int = Field(default=15, ge=0, le=30)
    deadline_due_today_points: int = Field(default=10, ge=0, le=30)
    deadline_due_soon_points: int = Field(default=5, ge=0, le=20)
    case_age_24h_points: int = Field(default=4, ge=0, le=20)
    case_age_72h_points: int = Field(default=8, ge=0, le=20)
    case_age_168h_points: int = Field(default=12, ge=0, le=25)
    failed_reverification_points: int = Field(default=8, ge=0, le=20)
    failed_reverification_cap: int = Field(default=16, ge=0, le=40)
    pending_approval_points: int = Field(default=4, ge=0, le=15)
    medium_threshold: int = Field(default=25, ge=1, le=99)
    high_threshold: int = Field(default=50, ge=1, le=99)
    critical_threshold: int = Field(default=75, ge=1, le=100)


def active_config(db: Session) -> RiskScoringConfig:
    cfg = db.scalar(select(RiskScoringConfig).order_by(RiskScoringConfig.version.desc()).limit(1))
    if cfg is None:
        cfg = RiskScoringConfig(
            id=uid(), version=1, config=RiskConfig().model_dump(mode="json"),
            note="Default explainable demonstration risk weights", created_at=now(),
        )
        db.add(cfg)
        db.flush()
    return cfg


def save_config(db: Session, user: User, config: dict, note: str) -> RiskScoringConfig:
    try:
        parsed = RiskConfig.model_validate(config)
    except ValueError as exc:
        raise invalid("Invalid risk scoring configuration", str(exc)) from exc
    if not (parsed.medium_threshold < parsed.high_threshold < parsed.critical_threshold):
        raise invalid("Thresholds must satisfy medium < high < critical")
    version = active_config(db).version + 1
    row = RiskScoringConfig(id=uid(), version=version, config=parsed.model_dump(mode="json"),
                            note=note.strip(), created_by=user.id, created_at=now())
    db.add(row)
    audit.record(db, user, "risk.config.update", "risk_scoring_config", str(version), note=note)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("Risk config changed concurrently; reload and retry") from exc
    return row


def _band(score: int, cfg: RiskConfig) -> str:
    if score >= cfg.critical_threshold:
        return "CRITICAL"
    if score >= cfg.high_threshold:
        return "HIGH"
    if score >= cfg.medium_threshold:
        return "MEDIUM"
    return "LOW"


def _parse_date(val: Any) -> date | None:
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


def _factor(code: str, label: str, points: int, max_points: int, value: Any, explanation: str) -> dict:
    return {"code": code, "label": label, "points": points, "max_points": max_points,
            "value": value, "explanation": explanation}


def assess_result(db: Session, result_id: str, *, user: User | None = None,
                  persist: bool = True, as_of: datetime | None = None) -> dict:
    """Compute explainable 0..100 operational risk score from stored deterministic facts."""
    result = db.get(Result, result_id)
    if not result:
        raise not_found("Reconciliation result")
    case = db.scalar(select(Case).where(Case.result_id == result.id))
    cfg_row = active_config(db)
    cfg = RiskConfig.model_validate(cfg_row.config)

    # Read settlement readiness without mutating it.
    settle_row = settlement.latest_assessment(db, result.id)
    if settle_row:
        settlement_blocked = settle_row.readiness_status == "BLOCKED"
        blocker_count = len(settle_row.blocking_reasons or [])
    else:
        preview = settlement.assess_result(db, result.id, persist=False)
        settlement_blocked = preview["readiness_status"] == "BLOCKED"
        blocker_count = len(preview["blocking_reasons"])

    factors: list[dict] = []

    # 1. Exposure / non-comparable currencies
    tiers = sorted(cfg.exposure_tiers, key=lambda t: t.threshold)
    max_exp_pts = max((t.points for t in tiers), default=0)
    if result.exposure is None:
        exp_pts = cfg.non_comparable_currency_points
        factors.append(_factor(
            "EXPOSURE_NON_COMPARABLE", "Non-comparable currency exposure",
            exp_pts, max(max_exp_pts, exp_pts), None,
            "Currencies differ or exposure cannot be expressed in one currency.",
        ))
    else:
        amt = abs(Decimal(result.exposure))
        exp_pts = 0
        for tier in tiers:
            if amt >= tier.threshold:
                exp_pts = tier.points
        factors.append(_factor(
            "FINANCIAL_EXPOSURE", "Discrepancy exposure",
            exp_pts, max_exp_pts, f"{format(amt, 'f')} {result.exposure_currency or ''}".strip(),
            f"Absolute recorded discrepancy is {format(amt, 'f')} {result.exposure_currency or ''}.",
        ))

    # 2. Mismatch / reconciliation status severity
    st_pts = cfg.status_points.get(result.status, 10)
    factors.append(_factor(
        "RECON_STATUS", "Reconciliation status severity",
        st_pts, max(cfg.status_points.values(), default=22), result.status,
        f"Deterministic reconciliation status is {result.status}.",
    ))

    # 3. High-risk mismatched identity/direction/currency fields
    mismatched_fields = [d.get("field") for d in (result.differences or [])]
    critical_fields = [f for f in mismatched_fields if f in cfg.high_risk_fields]
    field_pts = cfg.high_risk_field_points if critical_fields else 0
    factors.append(_factor(
        "CRITICAL_FIELD_MISMATCH", "High-risk field mismatch",
        field_pts, cfg.high_risk_field_points, critical_fields,
        (f"Critical fields differ: {', '.join(critical_fields)}."
         if critical_fields else "No ISIN, side or currency mismatch detected."),
    ))

    # 4. Settlement readiness blocker (scores even when financial discrepancy is 0!)
    s_pts = cfg.settlement_blocked_points if settlement_blocked else 0
    factors.append(_factor(
        "SETTLEMENT_READINESS", "Settlement readiness",
        s_pts, cfg.settlement_blocked_points,
        "BLOCKED" if settlement_blocked else "READY",
        (f"Settlement readiness is BLOCKED ({blocker_count} issue(s))."
         if settlement_blocked else "All settlement readiness checks passed."),
    ))

    # 5. Settlement deadline proximity
    snap = result.broker_snapshot or result.bank_snapshot or {}
    deadline = _parse_date(snap.get("settlement_date"))
    ref_time = as_of or now()
    today = ref_time.date()
    dl_pts = 0
    dl_note = "No settlement date recorded."
    if deadline and (not case or case.status not in ("RESOLVED", "CLOSED", "EXCLUDED")):
        days_left = (deadline - today).days
        if days_left < 0:
            dl_pts = cfg.deadline_overdue_points
            dl_note = f"Settlement date {deadline.isoformat()} is overdue by {-days_left} day(s)."
        elif days_left == 0:
            dl_pts = cfg.deadline_due_today_points
            dl_note = f"Settlement date {deadline.isoformat()} is today."
        elif days_left <= 2:
            dl_pts = cfg.deadline_due_soon_points
            dl_note = f"Settlement date {deadline.isoformat()} is in {days_left} day(s)."
        else:
            dl_note = f"Settlement date {deadline.isoformat()} is {days_left} day(s) away."
    factors.append(_factor(
        "SETTLEMENT_DEADLINE", "Settlement deadline proximity",
        dl_pts, cfg.deadline_overdue_points, deadline.isoformat() if deadline else None, dl_note,
    ))

    # 6. Case age (hours)
    age_hours = 0
    age_pts = 0
    if case and case.status not in ("RESOLVED", "CLOSED", "EXCLUDED"):
        from ..models import Batch
        batch = db.get(Batch, result.batch_id)
        opened = batch.created_at if batch else case.updated_at
        if opened.tzinfo is None:
            opened = opened.replace(tzinfo=timezone.utc)
        age_hours = max(0, int((ref_time - opened).total_seconds() // 3600))
        if age_hours >= 168:
            age_pts = cfg.case_age_168h_points
        elif age_hours >= 72:
            age_pts = cfg.case_age_72h_points
        elif age_hours >= 24:
            age_pts = cfg.case_age_24h_points
    factors.append(_factor(
        "CASE_AGE", "Open exception age",
        age_pts, cfg.case_age_168h_points, age_hours,
        f"Exception age is {age_hours} hour(s)." if case else "No open exception case.",
    ))

    # 7. Failed reverification attempts
    rev_history = ((case.reverification or {}).get("history") or []) if case else []
    failed_rev = sum(1 for item in rev_history if item.get("state") == "REVERIFICATION_FAILED")
    rev_pts = min(cfg.failed_reverification_cap, failed_rev * cfg.failed_reverification_points)
    factors.append(_factor(
        "FAILED_REVERIFICATION", "Failed reverifications",
        rev_pts, cfg.failed_reverification_cap, failed_rev,
        f"{failed_rev} failed reverification attempt(s) recorded.",
    ))

    # 8. Pending approval wait
    pending_app = bool(case and db.scalar(select(Approval.id).where(
        Approval.case_id == case.id, Approval.status == "PENDING").limit(1)))
    app_pts = cfg.pending_approval_points if pending_app else 0
    factors.append(_factor(
        "PENDING_APPROVAL", "Pending approval",
        app_pts, cfg.pending_approval_points, pending_app,
        "Exception is awaiting maker-checker approval." if pending_app else "No pending approval.",
    ))

    score = min(100, sum(f["points"] for f in factors))
    band = _band(score, cfg)
    input_hash = _hash({
        "result_id": result.id, "config_version": cfg_row.version, "score": score,
        "band": band, "settlement_blocked": settlement_blocked,
        "failed_rev": failed_rev, "pending_app": pending_app,
        "age_bucket": age_pts, "deadline": dl_pts,
    })

    latest = latest_assessment(db, result.id)
    if not persist:
        return {
            "id": latest.id if latest and latest.input_hash == input_hash else None,
            "result_id": result.id, "case_id": case.id if case else None,
            "version": latest.version if latest else 0,
            "config_version": cfg_row.version, "score": score, "band": band,
            "factors": factors,
            "exposure": format(result.exposure, "f") if result.exposure is not None else None,
            "exposure_currency": result.exposure_currency,
            "deadline_date": deadline.isoformat() if deadline else None,
            "case_age_hours": age_hours, "settlement_blocked": settlement_blocked,
            "failed_reverifications": failed_rev, "input_hash": input_hash,
            "explainable_note": "Deterministic weighted operational priority score; not an ML probability.",
        }

    if latest and latest.input_hash == input_hash:
        return serialize_assessment(latest)

    version = (latest.version if latest else 0) + 1
    row = RiskAssessment(
        id=uid(), result_id=result.id, case_id=case.id if case else None,
        version=version, config_version=cfg_row.version, score=score, band=band,
        factors=factors, exposure=result.exposure, exposure_currency=result.exposure_currency,
        deadline_date=deadline, case_age_hours=age_hours,
        settlement_blocked=settlement_blocked, failed_reverifications=failed_rev,
        input_hash=input_hash, evaluated_by=user.id if user else None, evaluated_at=now(),
    )
    db.add(row)
    db.flush()
    activity.emit(
        db, actor_id=user.id if user else None,
        case_id=case.id if case else None, batch_id=result.batch_id,
        stage="RISK_INTELLIGENCE",
        event_type="RISK_ASSESSED",
        status="DONE",
        message=f"Explainable risk score {score}/100 ({band})",
        dedup_key=f"risk:{result.id}:v{version}",
        related_type="risk_assessment", related_id=row.id,
        details={"score": score, "band": band, "settlement_blocked": settlement_blocked},
    )
    audit.record(db, user, "risk.assess", "risk_assessment", row.id,
                 result_id=result.id, version=version, score=score, band=band)
    db.commit()
    return serialize_assessment(row)


def serialize_assessment(row: RiskAssessment) -> dict:
    return {
        "id": row.id, "result_id": row.result_id, "case_id": row.case_id,
        "version": row.version, "config_version": row.config_version,
        "score": row.score, "band": row.band, "factors": row.factors,
        "exposure": format(row.exposure, "f") if row.exposure is not None else None,
        "exposure_currency": row.exposure_currency,
        "deadline_date": row.deadline_date.isoformat() if row.deadline_date else None,
        "case_age_hours": row.case_age_hours,
        "settlement_blocked": row.settlement_blocked,
        "failed_reverifications": row.failed_reverifications,
        "input_hash": row.input_hash, "evaluated_by": row.evaluated_by,
        "evaluated_at": row.evaluated_at.isoformat(),
        "explainable_note": "Deterministic weighted operational priority score; not an ML probability.",
    }


def latest_assessment(db: Session, result_id: str) -> RiskAssessment | None:
    return db.scalar(select(RiskAssessment).where(
        RiskAssessment.result_id == result_id
    ).order_by(RiskAssessment.version.desc()).limit(1))


def history(db: Session, result_id: str) -> list[dict]:
    rows = db.scalars(select(RiskAssessment).where(
        RiskAssessment.result_id == result_id
    ).order_by(RiskAssessment.version.desc())).all()
    return [serialize_assessment(r) for r in rows]


def summary(db: Session, batch_id: str | None = None) -> dict:
    query = select(Result)
    if batch_id:
        query = query.where(Result.batch_id == batch_id)
    results = list(db.scalars(query))
    bands = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    settlement_blocked_count = failed_rev_cases = unassessed = 0
    scores: list[int] = []
    top_items: list[dict] = []
    for res in results:
        latest = latest_assessment(db, res.id)
        if not latest:
            unassessed += 1
            continue
        bands[latest.band] = bands.get(latest.band, 0) + 1
        scores.append(latest.score)
        if latest.settlement_blocked:
            settlement_blocked_count += 1
        if latest.failed_reverifications > 0:
            failed_rev_cases += 1
        top_items.append({
            "result_id": res.id, "case_id": latest.case_id, "trade_ref": res.trade_ref,
            "score": latest.score, "band": latest.band,
            "settlement_blocked": latest.settlement_blocked,
            "exposure": format(res.exposure, "f") if res.exposure is not None else None,
            "exposure_currency": res.exposure_currency,
            "failed_reverifications": latest.failed_reverifications,
        })
    top_items.sort(key=lambda item: (-item["score"], item["trade_ref"]))
    return {
        "batch_id": batch_id, "total_results": len(results), "unassessed": unassessed,
        "bands": bands,
        "average_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
        "settlement_blocked_count": settlement_blocked_count,
        "failed_reverification_cases": failed_rev_cases,
        "top_risks": top_items[:10],
    }
