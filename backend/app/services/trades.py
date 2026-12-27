"""Changes to extracted records. The original `raw` values are never touched."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.errors import conflict, invalid, not_found
from ..engine.normalize import FIELDS, VALID, normalize
from ..models import Result, Trade, TradeCorrection, User
from . import activity, audit, documents


def get_locked(db: Session, trade_id: str) -> Trade:
    trade = db.scalar(select(Trade).where(Trade.id == trade_id).with_for_update())
    if not trade:
        raise not_found("Trade")
    return trade


def used_in_reconciliation(db: Session, trade_id: str) -> bool:
    return db.scalar(select(Result.id).where(
        (Result.bank_trade_id == trade_id) | (Result.broker_trade_id == trade_id)).limit(1)) is not None


def validate_changes(db: Session, trade: Trade, changes) -> dict:
    """Returns the canonical values the record would have after the change."""
    if not isinstance(changes, dict) or not changes:
        raise invalid("An amendment needs at least one changed field")
    unknown = set(changes) - set(FIELDS)
    if unknown:
        raise invalid(f"Unknown fields: {sorted(unknown)}")
    before = documents.canonical_values(trade)
    merged = {**before, **{k: (None if v in ("", None) else str(v)) for k, v in changes.items()}}
    result = normalize(merged, documents.aliases(db))
    errors = [i.as_dict() for i in result.issues if i.severity == "error"]
    if errors:
        raise invalid("The corrected record is still not valid", errors)
    return result.values


def apply_changes(db: Session, trade: Trade, changes: dict, reason: str, user: User,
                  source: str) -> None:
    before = documents.canonical_values(trade)
    # a review may confirm the values as they are, so there may be nothing to change
    values = validate_changes(db, trade, changes or {"trade_ref": before["trade_ref"]})
    for name, value in values.items():
        setattr(trade, name, value)
    trade.revision = (trade.revision or 1) + 1
    after = documents.canonical_values(trade)
    for name in FIELDS:
        if before[name] != after[name]:
            db.add(TradeCorrection(trade_id=trade.id, field=name, old_value=before[name],
                                   new_value=after[name], reason=reason, source=source,
                                   user_id=user.id))
    # a person has now verified the record against the source
    trade.issues, trade.validation_status = [], VALID
    db.flush()
    documents.mark_duplicates(db, trade.document_id)


def review(db: Session, user: User, trade_id: str, changes: dict, reason: str) -> Trade:
    """Fix an extraction mistake, or confirm flagged values as correct."""
    trade = get_locked(db, trade_id)
    if trade.validation_status == VALID and used_in_reconciliation(db, trade.id):
        raise conflict("This record has been reconciled. Request an amendment on the exception "
                       "so a second person can approve it.", "APPROVAL_REQUIRED")
    apply_changes(db, trade, changes, reason, user, "REVIEW")
    activity.emit(db, document_id=trade.document_id, actor_id=user.id, stage="EXTRACTION_REVIEW",
                  event_type="EXTRACTION_REVIEWED", status="DONE",
                  message=f"Trade row {trade.row_no + 1} reviewed",
                  dedup_key=f"trade:{trade.id}:revision:{trade.revision}:reviewed",
                  related_type="trade", related_id=trade.id)
    audit.record(db, user, "trade.review", "trade", trade.id, changes=changes, reason=reason)
    db.commit()
    return trade
