import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.errors import conflict, invalid, not_found
from ..engine import matching
from ..engine.rules import RuleConfig
from ..models import Batch, Case, CaseEvent, Document, Result, RuleSet, Trade, User, now
from . import audit, documents, jobs

log = logging.getLogger(__name__)


def active_rules(db: Session) -> RuleSet:
    rules = db.scalar(select(RuleSet).order_by(RuleSet.version.desc()).limit(1))
    if rules is None:
        rules = RuleSet(version=1, config=RuleConfig().model_dump(mode="json"),
                        note="Defaults: workbook tolerances; demonstration risk scores")
        db.add(rules)
        db.flush()
    return rules


def save_rules(db: Session, user: User, config: dict, note: str) -> RuleSet:
    """Rules are versioned; old batches keep the version they ran with."""
    try:
        parsed = RuleConfig.model_validate(config)
    except ValueError as exc:
        raise invalid("Invalid rule configuration", str(exc)) from exc
    version = active_rules(db).version + 1
    rules = RuleSet(version=version, config=parsed.model_dump(mode="json"), note=note,
                    created_by=user.id)
    db.add(rules)
    audit.record(db, user, "rules.update", "rules", str(version), config=rules.config, note=note)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise conflict("Rules were changed by someone else; reload and try again") from exc
    return rules


def create_batch(db: Session, user: User, name: str, inbound_ids: list[str],
                 outbound_ids: list[str], key: str | None) -> tuple[Batch, bool]:
    if key:
        existing = db.scalar(select(Batch).where(Batch.idempotency_key == f"{user.id}:{key}"))
        if existing:
            return existing, False
    for ids, wanted, label in ((inbound_ids, "BROKER_CONFIRMATION", "broker"),
                               (outbound_ids, "BANK_RECORD", "bank")):
        if not ids or len(set(ids)) != len(ids):
            raise invalid(f"Choose at least one {label} document, each only once")
        found = db.scalars(select(Document).where(Document.id.in_(ids))).all()
        bad = [d.filename for d in found if d.doc_type != wanted or d.status != "EXTRACTED"]
        if len(found) != len(ids) or bad:
            raise invalid(f"These are not processed {label} documents: {bad or 'unknown id'}")
    rules = active_rules(db)
    batch = Batch(name=name.strip() or "Reconciliation", rule_version=rules.version,
                  rule_snapshot=rules.config, engine_version=matching.ENGINE_VERSION,
                  inbound_document_ids=inbound_ids, outbound_document_ids=outbound_ids,
                  idempotency_key=f"{user.id}:{key}" if key else None, created_by=user.id)
    db.add(batch)
    db.flush()
    audit.record(db, user, "reconciliation.create", "batch", batch.id, inbound=inbound_ids,
                 outbound=outbound_ids, rule_version=rules.version)
    db.commit()
    return batch, True


def _record(trade: Trade) -> matching.Record:
    return matching.Record(id=trade.id, status=trade.validation_status,
                           **{f: getattr(trade, f) for f in matching.FIELDS})


def snapshot(trade: Trade | None) -> dict | None:
    if trade is None:
        return None
    return {**documents.canonical_values(trade), "trade_id": trade.id,
            "document_id": trade.document_id, "source_file": trade.document.filename,
            "page": trade.page, "row": trade.row_no, "validation_status": trade.validation_status,
            "raw": trade.raw}


def run(db: Session, batch_id: str) -> None:
    """All results commit together or not at all."""
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    if batch is None or batch.status != "QUEUED":
        db.rollback()
        return
    batch.status, batch.started_at = "RUNNING", now()
    db.commit()
    try:
        trades: dict[str, Trade] = {}
        sides = {}
        for side, ids in (("inbound", batch.inbound_document_ids),
                          ("outbound", batch.outbound_document_ids)):
            order = {d: i for i, d in enumerate(ids)}
            rows = db.scalars(select(Trade).where(Trade.document_id.in_(ids), ~Trade.excluded)
                              .order_by(Trade.page, Trade.row_no)).all()
            rows = sorted(rows, key=lambda t: order[t.document_id])
            trades.update({t.id: t for t in rows})
            sides[side] = [_record(t) for t in rows]
        rules = RuleConfig.model_validate(batch.rule_snapshot)
        results = matching.reconcile(sides["inbound"], sides["outbound"], rules)

        for position, item in enumerate(results):
            bank = trades.get(item.bank.id) if item.bank else None
            broker = trades.get(item.broker.id) if item.broker else None
            source = bank or broker or trades[item.related_ids[0]]
            row = Result(
                batch_id=batch.id, position=position, trade_ref=item.trade_ref,
                status=item.status, stock=item.stock, counterparty=source.counterparty,
                trade_date=source.trade_date, bank_trade_id=bank.id if bank else None,
                broker_trade_id=broker.id if broker else None, bank_snapshot=snapshot(bank),
                broker_snapshot=snapshot(broker),
                differences=[{"field": d.field, "bank_value": d.bank_value,
                              "broker_value": d.broker_value,
                              "difference": matching.show(d.difference)} for d in item.differences],
                financial_flags=item.financial_flags, exposure=item.exposure,
                exposure_currency=item.exposure_currency, priority=item.priority,
                risk_score=item.risk_score, triggered_rules=item.triggered_rules,
                explanation=item.explanation, suggested_action=item.suggested_action,
                related_trade_ids=item.related_ids)
            db.add(row)
            if item.status != matching.MATCHED:
                db.flush()
                case = Case(result_id=row.id)
                db.add(case)
                db.flush()
                db.add(CaseEvent(case_id=case.id, kind="CREATED",
                                 message=f"{item.status}: {item.explanation}"))
        batch.summary = matching.summarize(results, len(sides["inbound"]), len(sides["outbound"]))
        batch.status, batch.completed_at, batch.error = "COMPLETED", now(), None
        audit.record(db, None, "reconciliation.completed", "batch", batch.id, summary=batch.summary)
        db.commit()
    except Exception:
        db.rollback()
        log.exception("reconciliation failed", extra={"fields": {"batch_id": batch_id}})
        failed = db.get(Batch, batch_id)
        failed.status, failed.error = "FAILED", "Reconciliation failed. No results were saved."
        audit.record(db, None, "reconciliation.failed", "batch", batch_id)
        db.commit()


def retry(db: Session, user: User, batch_id: str) -> Batch:
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    if not batch:
        raise not_found("Batch")
    stuck = batch.status == "RUNNING" and jobs.stale(batch.started_at)
    if batch.status not in ("FAILED", "QUEUED") and not stuck:
        raise conflict("Only failed or stuck batches can be retried; "
                       "create a new batch to re-run completed data")
    batch.status, batch.error = "QUEUED", None
    audit.record(db, user, "reconciliation.retry", "batch", batch.id)
    db.commit()
    return batch


def latest_completed(db: Session) -> Batch | None:
    return db.scalar(select(Batch).where(Batch.status == "COMPLETED")
                     .order_by(Batch.created_at.desc()).limit(1))


def result_count(db: Session, batch_id: str) -> int:
    return db.scalar(select(func.count()).select_from(Result).where(Result.batch_id == batch_id))
