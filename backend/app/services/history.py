"""Phase 18: Historical intelligence derived strictly from actual stored records.

Approved historical resolutions are surfaced as supporting evidence only, never as
automatic proof or approval.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta, timezone
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.errors import not_found
from ..models import (Approval, Batch, Case, CaseEvent, Result, SettlementAssessment, now)


def _utc(dt):
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def broker_metrics(db: Session, *, days: int = 90, broker: str | None = None) -> list[dict]:
    cutoff = now() - timedelta(days=days)
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.created_at >= cutoff))}
    if not batches:
        return []
    results = list(db.scalars(select(Result).where(Result.batch_id.in_(list(batches)))))
    if broker:
        results = [r for r in results if (r.counterparty or "").casefold() == broker.strip().casefold()]
    cases_by_result = {c.result_id: c for c in db.scalars(
        select(Case).where(Case.result_id.in_([r.id for r in results]))) } if results else {}

    buckets: dict[str, dict] = {}
    ref_time = now()
    for res in results:
        name = res.counterparty or "Unknown Broker"
        b = buckets.setdefault(name, {
            "broker": name, "total_trades": 0, "matched": 0, "exceptions": 0,
            "open_cases": 0, "high_priority_open": 0, "failed_reverifications": 0,
            "settlement_blocked": 0, "open_ages_hours": [], "resolution_hours": [],
            "categories": Counter(), "mismatched_fields": Counter(),
        })
        b["total_trades"] += 1
        if res.status == "MATCHED":
            b["matched"] += 1
        else:
            b["exceptions"] += 1
            b["categories"][res.status] += 1
            for diff in (res.differences or []):
                b["mismatched_fields"][diff.get("field", "unknown")] += 1

        latest_settle = db.scalar(select(SettlementAssessment).where(
            SettlementAssessment.result_id == res.id
        ).order_by(SettlementAssessment.version.desc()).limit(1))
        if latest_settle and latest_settle.readiness_status == "BLOCKED":
            b["settlement_blocked"] += 1

        case = cases_by_result.get(res.id)
        if not case:
            continue
        opened = _utc(batches[res.batch_id].created_at)
        rev_hist = (case.reverification or {}).get("history") or []
        b["failed_reverifications"] += sum(1 for h in rev_hist if h.get("state") == "REVERIFICATION_FAILED")

        if case.status in ("RESOLVED", "CLOSED"):
            closed_event = db.scalar(select(CaseEvent).where(
                CaseEvent.case_id == case.id,
                CaseEvent.kind.in_(("REVERIFIED", "RESOLVED", "CLOSED")),
            ).order_by(CaseEvent.at.desc()).limit(1))
            resolved_at = _utc(closed_event.at if closed_event else case.updated_at)
            b["resolution_hours"].append(max(0.0, (resolved_at - opened).total_seconds() / 3600))
        else:
            b["open_cases"] += 1
            if res.priority == "HIGH":
                b["high_priority_open"] += 1
            b["open_ages_hours"].append(max(0.0, (ref_time - opened).total_seconds() / 3600))

    output = []
    for name, b in buckets.items():
        total = b["total_trades"]
        exc_rate = round((b["exceptions"] / total) * 100, 2) if total else 0.0
        ages = b["open_ages_hours"]
        res_hrs = b["resolution_hours"]
        output.append({
            "broker": name,
            "total_trades": total,
            "matched": b["matched"],
            "exceptions": b["exceptions"],
            "exception_rate_pct": exc_rate,
            "open_cases": b["open_cases"],
            "high_priority_open": b["high_priority_open"],
            "settlement_blocked_count": b["settlement_blocked"],
            "failed_reverifications": b["failed_reverifications"],
            "avg_open_age_hours": round(sum(ages) / len(ages), 1) if ages else 0.0,
            "avg_resolution_hours": round(sum(res_hrs) / len(res_hrs), 1) if res_hrs else None,
            "median_resolution_hours": round(median(res_hrs), 1) if res_hrs else None,
            "recurring_categories": [{"category": k, "count": v}
                                     for k, v in b["categories"].most_common(5)],
            "recurring_fields": [{"field": k, "count": v}
                                 for k, v in b["mismatched_fields"].most_common(5)],
        })
    output.sort(key=lambda item: (-item["exception_rate_pct"], -item["exceptions"], item["broker"]))
    return output


def similar_resolutions(db: Session, *, case_id: str | None = None,
                        result_id: str | None = None, limit: int = 5) -> dict:
    """Surface approved historical resolutions as supporting evidence only (never proof)."""
    if case_id:
        case = db.get(Case, case_id)
        if not case:
            raise not_found("Exception")
        target = case.result
    elif result_id:
        target = db.get(Result, result_id)
        if not target:
            raise not_found("Reconciliation result")
        case = db.scalar(select(Case).where(Case.result_id == target.id))
    else:
        raise not_found("Target case or result")

    target_fields = {d.get("field") for d in (target.differences or [])}
    target_cp = (target.counterparty or "").casefold()
    target_isin = ((target.broker_snapshot or {}).get("isin")
                   or (target.bank_snapshot or {}).get("isin"))

    resolved_cases = list(db.scalars(select(Case).where(
        Case.status.in_(("RESOLVED", "CLOSED")),
    ).order_by(Case.updated_at.desc()).limit(200)))

    scored = []
    for past in resolved_cases:
        if case and past.id == case.id:
            continue
        p_res = past.result
        if not p_res:
            continue
        overlap = 0
        reasons = []
        if p_res.status == target.status:
            overlap += 3
            reasons.append(f"same status ({p_res.status})")
        past_fields = {d.get("field") for d in (p_res.differences or [])}
        common_fields = sorted(f for f in (target_fields & past_fields) if f)
        if common_fields:
            overlap += 2 * len(common_fields)
            reasons.append(f"matching mismatched field(s): {', '.join(common_fields)}")
        if target_cp and (p_res.counterparty or "").casefold() == target_cp:
            overlap += 2
            reasons.append("same counterparty")
        past_isin = ((p_res.broker_snapshot or {}).get("isin")
                     or (p_res.bank_snapshot or {}).get("isin"))
        if target_isin and past_isin == target_isin:
            overlap += 1
            reasons.append("same ISIN")
        if overlap == 0:
            continue
        approval = db.scalar(select(Approval).where(
            Approval.case_id == past.id, Approval.status == "APPROVED"
        ).order_by(Approval.decided_at.desc()).limit(1))
        batch = db.get(Batch, p_res.batch_id)
        scored.append((overlap, {
            "case_id": past.id, "result_id": p_res.id, "trade_ref": p_res.trade_ref,
            "counterparty": p_res.counterparty, "status": p_res.status,
            "mismatched_fields": sorted(f for f in past_fields if f),
            "resolution_notes": past.resolution_notes,
            "approval_id": approval.id if approval else None,
            "approval_kind": approval.kind if approval else None,
            "approved_at": approval.decided_at.isoformat() if (approval and approval.decided_at) else None,
            "rule_version": batch.rule_version if batch else None,
            "reverification_state": (past.reverification or {}).get("state"),
            "similarity_score": overlap, "match_reasons": reasons,
            "supporting_evidence_only": True, "automatic_proof": False,
        }))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["trade_ref"]))
    return {
        "target_result_id": target.id, "target_case_id": case.id if case else None,
        "supporting_evidence_only": True, "automatic_proof": False,
        "notice": "Historical resolutions are supporting context only and never prove or auto-resolve the current trade.",
        "items": [item for _, item in scored[:limit]],
    }


def summary(db: Session, *, days: int = 90) -> dict:
    brokers = broker_metrics(db, days=days)
    total_trades = sum(b["total_trades"] for b in brokers)
    total_exceptions = sum(b["exceptions"] for b in brokers)
    cat_counts: Counter = Counter()
    field_counts: Counter = Counter()
    for b in brokers:
        for c in b["recurring_categories"]:
            cat_counts[c["category"]] += c["count"]
        for f in b["recurring_fields"]:
            field_counts[f["field"]] += f["count"]
    return {
        "window_days": days,
        "total_trades": total_trades,
        "total_exceptions": total_exceptions,
        "overall_exception_rate_pct": round((total_exceptions / total_trades) * 100, 2) if total_trades else 0.0,
        "broker_count": len(brokers),
        "brokers": brokers,
        "top_categories": [{"category": k, "count": v} for k, v in cat_counts.most_common(10)],
        "top_fields": [{"field": k, "count": v} for k, v in field_counts.most_common(10)],
        "supporting_evidence_only_note": "Derived strictly from stored operational records; no synthetic projections.",
    }
