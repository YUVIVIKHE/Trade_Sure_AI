"""Phase 16: Versioned SSI, market calendar, and deterministic settlement readiness validation.

Readiness (`READY` | `BLOCKED`) is strictly separate from actual settlement
(`NOT_SETTLED` | `SETTLEMENT_PENDING` | `SETTLED` | `FAILED`). No real transfer of
funds or securities is performed or implied.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.errors import conflict, forbidden, invalid, not_found
from ..models import (Batch, Broker, Case, Result, RuleSet, SettlementAssessment,
                      SettlementCalendar, SettlementInstruction, Trade, User, now, uid)
from . import activity, audit

ACTUAL_STATUSES = ("NOT_SETTLED", "SETTLEMENT_PENDING", "SETTLED", "FAILED")


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canon(value).encode("utf-8")).hexdigest()


def _norm_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split()).casefold()


def _norm_acct(value: Any) -> str:
    return "".join(ch for ch in str(value or "").upper() if ch.isalnum())


def is_business_day(day: date, weekend_days: list[int], holidays: set[str]) -> bool:
    return day.weekday() not in set(weekend_days) and day.isoformat() not in holidays


def add_business_days(start: date, days: int, weekend_days: list[int], holidays: set[str]) -> date:
    current = start
    remaining = max(0, days)
    while remaining > 0:
        current += timedelta(days=1)
        if is_business_day(current, weekend_days, holidays):
            remaining -= 1
    return current


# --- Versioned Settlement Calendars ---

def create_calendar(db: Session, user: User, *, market: str, currency: str, name: str,
                    settlement_cycle_days: int = 1, weekend_days: list[int] | None = None,
                    holidays: list[date] | None = None, effective_from: date | None = None,
                    effective_to: date | None = None, notes: str = "") -> SettlementCalendar:
    market_key = market.strip().upper()
    ccy = currency.strip().upper()
    if len(ccy) != 3 or not ccy.isalpha():
        raise invalid("currency must be a 3-letter ISO code")
    weekends = sorted(set(weekend_days if weekend_days is not None else [5, 6]))
    if any(d < 0 or d > 6 for d in weekends) or len(weekends) >= 7:
        raise invalid("weekend_days must contain 0..6 (Monday=0..Sunday=6) and leave business days")
    if effective_from and effective_to and effective_to < effective_from:
        raise invalid("effective_to must be on or after effective_from")
    latest = db.scalar(select(func.max(SettlementCalendar.version)).where(
        SettlementCalendar.market == market_key, SettlementCalendar.currency == ccy)) or 0
    cal = SettlementCalendar(
        id=uid(), market=market_key, currency=ccy, version=latest + 1, name=name.strip(),
        settlement_cycle_days=settlement_cycle_days, weekend_days=weekends,
        holidays=sorted({d.isoformat() for d in (holidays or [])}),
        effective_from=effective_from, effective_to=effective_to,
        status="DRAFT", notes=notes.strip(), created_by=user.id, created_at=now(),
    )
    db.add(cal)
    db.flush()
    audit.record(db, user, "settlement.calendar.create", "settlement_calendar", cal.id,
                 market=cal.market, currency=cal.currency, version=cal.version)
    db.commit()
    return cal


def approve_calendar(db: Session, user: User, calendar_id: str, comment: str = "") -> SettlementCalendar:
    cal = db.scalar(select(SettlementCalendar).where(
        SettlementCalendar.id == calendar_id).with_for_update())
    if not cal:
        raise not_found("Settlement calendar")
    if cal.status != "DRAFT":
        raise conflict("Only draft settlement calendars can be approved")
    if cal.created_by == user.id:
        raise forbidden("You cannot approve a settlement calendar you created (maker-checker)")
    for prior in db.scalars(select(SettlementCalendar).where(
        SettlementCalendar.market == cal.market,
        SettlementCalendar.currency == cal.currency,
        SettlementCalendar.status == "APPROVED",
        SettlementCalendar.id != cal.id,
    )):
        prior.status = "ARCHIVED"
    cal.status, cal.approved_by, cal.approved_at = "APPROVED", user.id, now()
    if comment:
        cal.notes = (cal.notes + "\nApproval: " + comment).strip()
    audit.record(db, user, "settlement.calendar.approve", "settlement_calendar", cal.id,
                 market=cal.market, currency=cal.currency, version=cal.version, comment=comment)
    db.commit()
    return cal


def archive_calendar(db: Session, user: User, calendar_id: str) -> SettlementCalendar:
    cal = db.scalar(select(SettlementCalendar).where(
        SettlementCalendar.id == calendar_id).with_for_update())
    if not cal:
        raise not_found("Settlement calendar")
    if cal.status == "ARCHIVED":
        return cal
    cal.status = "ARCHIVED"
    audit.record(db, user, "settlement.calendar.archive", "settlement_calendar", cal.id)
    db.commit()
    return cal


def active_calendar(db: Session, market: str, currency: str,
                    as_of: date | None = None) -> SettlementCalendar | None:
    ccy = (currency or "").upper()
    mk = (market or "DEFAULT").upper()
    candidates = list(db.scalars(select(SettlementCalendar).where(
        SettlementCalendar.currency == ccy,
        SettlementCalendar.status == "APPROVED",
        SettlementCalendar.market.in_([mk, "DEFAULT"]),
    ).order_by(SettlementCalendar.version.desc())))
    matching_market = [c for c in candidates if c.market == mk]
    ordered = matching_market if matching_market else candidates
    for cal in ordered:
        if as_of:
            if cal.effective_from and as_of < cal.effective_from:
                continue
            if cal.effective_to and as_of > cal.effective_to:
                continue
        return cal
    return None


# --- Versioned Standing Settlement Instructions (SSI) ---

def create_ssi(db: Session, user: User, *, counterparty: str, currency: str, account_number: str,
               beneficiary_name: str, effective_from: date, market: str = "DEFAULT",
               family_id: str | None = None, broker_id: str | None = None,
               security_isin: str | None = None, bic_swift: str = "", depository: str = "",
               settlement_cycle_days: int = 1, effective_to: date | None = None,
               notes: str = "") -> SettlementInstruction:
    ccy = currency.strip().upper()
    if len(ccy) != 3 or not ccy.isalpha():
        raise invalid("currency must be a 3-letter ISO code")
    if effective_to and effective_to < effective_from:
        raise invalid("effective_to must be on or after effective_from")
    if broker_id and not db.get(Broker, broker_id):
        raise invalid("broker_id does not exist")
    isin = security_isin.strip().upper() if security_isin else None
    fam = family_id or uid()
    latest = db.scalar(select(func.max(SettlementInstruction.version)).where(
        SettlementInstruction.family_id == fam)) or 0
    ssi = SettlementInstruction(
        id=uid(), family_id=fam, version=latest + 1, broker_id=broker_id,
        counterparty=counterparty.strip(), currency=ccy, market=market.strip().upper(),
        security_isin=isin, account_number=account_number.strip(),
        beneficiary_name=beneficiary_name.strip(), bic_swift=bic_swift.strip().upper(),
        depository=depository.strip(), settlement_cycle_days=settlement_cycle_days,
        effective_from=effective_from, effective_to=effective_to,
        status="DRAFT", notes=notes.strip(), created_by=user.id, created_at=now(),
    )
    db.add(ssi)
    db.flush()
    audit.record(db, user, "settlement.ssi.create", "settlement_instruction", ssi.id,
                 family_id=ssi.family_id, version=ssi.version,
                 counterparty=ssi.counterparty, currency=ssi.currency)
    db.commit()
    return ssi


def approve_ssi(db: Session, user: User, ssi_id: str, comment: str = "") -> SettlementInstruction:
    ssi = db.scalar(select(SettlementInstruction).where(
        SettlementInstruction.id == ssi_id).with_for_update())
    if not ssi:
        raise not_found("Standing settlement instruction")
    if ssi.status != "DRAFT":
        raise conflict("Only draft SSI versions can be approved")
    if ssi.created_by == user.id:
        raise forbidden("You cannot approve an SSI you created (maker-checker)")
    ssi.status, ssi.approved_by, ssi.approved_at = "APPROVED", user.id, now()
    if comment:
        ssi.notes = (ssi.notes + "\nApproval: " + comment).strip()
    audit.record(db, user, "settlement.ssi.approve", "settlement_instruction", ssi.id,
                 family_id=ssi.family_id, version=ssi.version, comment=comment)
    db.commit()
    return ssi


def archive_ssi(db: Session, user: User, ssi_id: str, status: str = "ARCHIVED") -> SettlementInstruction:
    if status not in ("ARCHIVED", "EXPIRED"):
        raise invalid("status must be ARCHIVED or EXPIRED")
    ssi = db.scalar(select(SettlementInstruction).where(
        SettlementInstruction.id == ssi_id).with_for_update())
    if not ssi:
        raise not_found("Standing settlement instruction")
    ssi.status = status
    audit.record(db, user, f"settlement.ssi.{status.lower()}", "settlement_instruction", ssi.id)
    db.commit()
    return ssi


def _resolve_ssis(db: Session, counterparty: str | None, currency: str | None,
                  market: str, isin: str | None, as_of: date | None) -> dict:
    if not counterparty or not currency:
        return {"active": [], "expired": [], "future": []}
    rows = list(db.scalars(select(SettlementInstruction).where(
        SettlementInstruction.currency == currency.upper(),
        SettlementInstruction.status.in_(("APPROVED", "EXPIRED")),
    )))
    cp_norm = _norm_text(counterparty)
    mk = (market or "DEFAULT").upper()
    matched = [r for r in rows if _norm_text(r.counterparty) == cp_norm
               and r.market in (mk, "DEFAULT")
               and (r.security_isin is None or (isin and r.security_isin.upper() == isin.upper()))]
    # Prefer ISIN-specific and exact-market instructions only when they are strictly more specific.
    if isin and any(r.security_isin and r.security_isin.upper() == isin.upper() for r in matched):
        matched = [r for r in matched if r.security_isin and r.security_isin.upper() == isin.upper()]
    if any(r.market == mk for r in matched):
        matched = [r for r in matched if r.market == mk]

    ref_date = as_of or date.today()
    active, expired, future = [], [], []
    for row in matched:
        if row.status == "EXPIRED" or (row.effective_to and row.effective_to < ref_date):
            expired.append(row)
        elif row.effective_from > ref_date:
            future.append(row)
        else:
            active.append(row)
    return {"active": active, "expired": expired, "future": future}


def _extract_ssi_fields(snapshot: dict | None, live_raw: dict | None,
                        override: dict[str, Any] | None) -> dict[str, str]:
    sources = [override or {}, live_raw or {}, (snapshot or {}).get("raw") or {}]
    aliases = {
        "account_number": ("account_number", "settlement_account", "ssi_account", "account_no", "account"),
        "beneficiary_name": ("beneficiary_name", "beneficiary", "account_name"),
        "bic_swift": ("bic_swift", "bic", "swift_code", "swift"),
        "depository": ("depository", "custodian", "clearing_house"),
        "market": ("market", "exchange", "venue"),
    }
    found: dict[str, str] = {}
    for canonical, keys in aliases.items():
        for src in sources:
            if not isinstance(src, dict):
                continue
            lower_map = {str(k).strip().lower(): v for k, v in src.items()}
            for key in keys:
                val = lower_map.get(key)
                if val is not None and str(val).strip() != "":
                    found[canonical] = str(val).strip()
                    break
            if canonical in found:
                break
    return found


def has_settlement_context(db: Session, result: Result) -> bool:
    """True when active/expired SSIs or approved calendars apply to this trade."""
    snap = result.broker_snapshot or result.bank_snapshot or {}
    cp = result.counterparty or snap.get("counterparty")
    ccy = result.exposure_currency or snap.get("currency")
    if not cp or not ccy:
        return False
    cp_norm = _norm_text(cp)
    has_ssi = any(
        _norm_text(r.counterparty) == cp_norm
        for r in db.scalars(select(SettlementInstruction).where(
            SettlementInstruction.currency == ccy.upper(),
            SettlementInstruction.status.in_(("APPROVED", "EXPIRED")),
        ))
    )
    has_cal = db.scalar(select(SettlementCalendar.id).where(
        SettlementCalendar.currency == ccy.upper(),
        SettlementCalendar.status == "APPROVED",
    ).limit(1)) is not None
    return bool(has_ssi or has_cal)


def _parse_iso_date(val: Any) -> date | None:
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _check(code: str, field: str, status: str, message: str, *,
           expected: Any = None, actual: Any = None, severity: str = "blocking") -> dict:
    return {"code": code, "field": field, "status": status, "expected": expected,
            "actual": actual, "message": message, "severity": severity}


def assess_result(db: Session, result_id: str, *, user: User | None = None,
                  market: str | None = None, broker_ssi: dict[str, Any] | None = None,
                  actual_settlement_status: str | None = None,
                  persist: bool = True) -> dict:
    """Evaluate settlement readiness independently of financial discrepancy and actual settlement."""
    result = db.get(Result, result_id)
    if not result:
        raise not_found("Reconciliation result")
    case = db.scalar(select(Case).where(Case.result_id == result.id))
    batch = db.get(Batch, result.batch_id)
    bank_trade = db.get(Trade, result.bank_trade_id) if result.bank_trade_id else None
    broker_trade = db.get(Trade, result.broker_trade_id) if result.broker_trade_id else None

    bank = result.bank_snapshot or {}
    broker = result.broker_snapshot or {}
    # Use live canonical trade fields for amended values while keeping snapshots traceable.
    bank_cp = (bank_trade.counterparty if bank_trade else None) or bank.get("counterparty")
    broker_cp = (broker_trade.counterparty if broker_trade else None) or broker.get("counterparty")
    bank_ccy = (bank_trade.currency if bank_trade else None) or bank.get("currency")
    broker_ccy = (broker_trade.currency if broker_trade else None) or broker.get("currency")
    bank_isin = (bank_trade.isin if bank_trade else None) or bank.get("isin")
    broker_isin = (broker_trade.isin if broker_trade else None) or broker.get("isin")
    bank_td = (bank_trade.trade_date if bank_trade else None) or _parse_iso_date(bank.get("trade_date"))
    broker_td = (broker_trade.trade_date if broker_trade else None) or _parse_iso_date(broker.get("trade_date"))
    bank_sd = (bank_trade.settlement_date if bank_trade else None) or _parse_iso_date(bank.get("settlement_date"))
    broker_sd = (broker_trade.settlement_date if broker_trade else None) or _parse_iso_date(broker.get("settlement_date"))

    broker_ssi_fields = _extract_ssi_fields(broker, broker_trade.raw if broker_trade else None, broker_ssi)
    resolved_market = (market or broker_ssi_fields.get("market") or "DEFAULT").strip().upper()
    counterparty = bank_cp or broker_cp or result.counterparty
    currency = bank_ccy or broker_ccy or result.exposure_currency
    isin = bank_isin or broker_isin
    trade_date = bank_td or broker_td
    settle_date = broker_sd or bank_sd

    checks: list[dict] = []
    # 1. Counterparty agreement
    if not bank_cp or not broker_cp:
        checks.append(_check("COUNTERPARTY_MISSING", "counterparty", "FAIL",
                             "Both internal and broker counterparties are required for settlement readiness.",
                             expected=bank_cp, actual=broker_cp))
    elif _norm_text(bank_cp) != _norm_text(broker_cp):
        checks.append(_check("COUNTERPARTY_MISMATCH", "counterparty", "FAIL",
                             "Broker counterparty does not match OMS counterparty.",
                             expected=bank_cp, actual=broker_cp))
    else:
        checks.append(_check("COUNTERPARTY_OK", "counterparty", "PASS",
                             "Counterparties agree.", expected=bank_cp, actual=broker_cp, severity="info"))

    # 2. Currency agreement
    if not bank_ccy or not broker_ccy:
        checks.append(_check("CURRENCY_MISSING", "currency", "FAIL",
                             "Both internal and broker settlement currencies are required.",
                             expected=bank_ccy, actual=broker_ccy))
    elif bank_ccy.upper() != broker_ccy.upper():
        checks.append(_check("CURRENCY_MISMATCH", "currency", "FAIL",
                             "Settlement currency conflicts between internal record and broker confirmation.",
                             expected=bank_ccy, actual=broker_ccy))
    else:
        checks.append(_check("CURRENCY_OK", "currency", "PASS",
                             "Currencies agree.", expected=bank_ccy, actual=broker_ccy, severity="info"))

    # 3. Trade & settlement dates
    if not bank_td or not broker_td or not bank_sd or not broker_sd:
        checks.append(_check("DATES_MISSING", "settlement_date", "FAIL",
                             "Trade date and settlement date are required on both sides.",
                             expected={"trade_date": str(bank_td) if bank_td else None,
                                       "settlement_date": str(bank_sd) if bank_sd else None},
                             actual={"trade_date": str(broker_td) if broker_td else None,
                                     "settlement_date": str(broker_sd) if broker_sd else None}))
    elif bank_td != broker_td or bank_sd != broker_sd:
        checks.append(_check("DATES_MISMATCH", "settlement_date", "FAIL",
                             "Trade or settlement date differs between OMS and broker confirmation.",
                             expected={"trade_date": bank_td.isoformat(), "settlement_date": bank_sd.isoformat()},
                             actual={"trade_date": broker_td.isoformat(), "settlement_date": broker_sd.isoformat()}))
    elif settle_date < trade_date:
        checks.append(_check("SETTLEMENT_BEFORE_TRADE", "settlement_date", "FAIL",
                             "Settlement date precedes trade date.",
                             expected=f">= {trade_date.isoformat()}", actual=settle_date.isoformat()))
    else:
        checks.append(_check("DATES_OK", "settlement_date", "PASS",
                             "Trade and settlement dates agree and are ordered validly.",
                             expected=bank_sd.isoformat(), actual=broker_sd.isoformat(), severity="info"))

    # 4. Market calendar checks
    cal = active_calendar(db, resolved_market, currency or "", settle_date) if currency else None
    if cal and settle_date:
        holiday_set = set(cal.holidays or [])
        if not is_business_day(settle_date, cal.weekend_days or [5, 6], holiday_set):
            checks.append(_check("NON_BUSINESS_DAY", "settlement_date", "FAIL",
                                 f"Settlement date {settle_date.isoformat()} falls on a weekend or market holiday ({cal.name} v{cal.version}).",
                                 expected="business day", actual=settle_date.isoformat()))
        else:
            checks.append(_check("CALENDAR_BUSINESS_DAY_OK", "settlement_date", "PASS",
                                 f"Settlement date is a valid business day ({cal.name} v{cal.version}).",
                                 expected="business day", actual=settle_date.isoformat(), severity="info"))
        if trade_date:
            expected_sd = add_business_days(trade_date, cal.settlement_cycle_days,
                                            cal.weekend_days or [5, 6], holiday_set)
            if settle_date < expected_sd:
                checks.append(_check("EARLY_SETTLEMENT_CYCLE", "settlement_date", "FAIL",
                                     f"Settlement date is earlier than T+{cal.settlement_cycle_days} ({expected_sd.isoformat()}).",
                                     expected=expected_sd.isoformat(), actual=settle_date.isoformat()))
            elif settle_date > expected_sd:
                checks.append(_check("EXTENDED_SETTLEMENT_CYCLE", "settlement_date", "WARN",
                                     f"Settlement date is later than standard T+{cal.settlement_cycle_days} ({expected_sd.isoformat()}).",
                                     expected=expected_sd.isoformat(), actual=settle_date.isoformat(), severity="warning"))
    elif currency:
        checks.append(_check("CALENDAR_NOT_CONFIGURED", "calendar", "WARN",
                             f"No approved settlement calendar configured for {resolved_market}/{currency}; holiday check skipped.",
                             severity="warning"))

    # 5. Standing Settlement Instructions (SSI)
    ssi_candidates = _resolve_ssis(db, counterparty, currency, resolved_market, isin, settle_date or trade_date)
    selected_ssi: SettlementInstruction | None = None
    if len(ssi_candidates["active"]) > 1:
        ids = [f"{s.family_id}:v{s.version}" for s in ssi_candidates["active"]]
        checks.append(_check("CONFLICTING_SSI", "ssi", "FAIL",
                             "Multiple active approved SSIs conflict for this counterparty, currency and market.",
                             expected="1 active approved SSI", actual=ids))
    elif len(ssi_candidates["active"]) == 0:
        if ssi_candidates["expired"]:
            exp = ssi_candidates["expired"][0]
            checks.append(_check("EXPIRED_SSI", "ssi", "FAIL",
                                 f"Only expired SSI found ({exp.id}, expired {exp.effective_to}).",
                                 expected="active approved SSI",
                                 actual={"ssi_id": exp.id, "effective_to": str(exp.effective_to)}))
        elif ssi_candidates["future"]:
            fut = ssi_candidates["future"][0]
            checks.append(_check("SSI_NOT_YET_EFFECTIVE", "ssi", "FAIL",
                                 f"Approved SSI is not yet effective on settlement date (starts {fut.effective_from}).",
                                 expected=str(settle_date or trade_date),
                                 actual=str(fut.effective_from)))
        else:
            checks.append(_check("MISSING_SSI", "ssi", "FAIL",
                                 "No approved standing settlement instruction (SSI) found for counterparty/currency.",
                                 expected="active approved SSI", actual=None))
    else:
        selected_ssi = ssi_candidates["active"][0]
        checks.append(_check("SSI_ACTIVE", "ssi", "PASS",
                             f"Matched approved SSI v{selected_ssi.version} ({selected_ssi.account_number}).",
                             expected=selected_ssi.id, actual=selected_ssi.id, severity="info"))
        # Field-level validation against broker-supplied SSI values (even when gross diff == 0!).
        comparisons = (
            ("account_number", selected_ssi.account_number, _norm_acct),
            ("beneficiary_name", selected_ssi.beneficiary_name, _norm_text),
            ("bic_swift", selected_ssi.bic_swift, lambda v: str(v or "").strip().upper()),
            ("depository", selected_ssi.depository, _norm_text),
        )
        for field_name, expected_val, norm_fn in comparisons:
            actual_val = broker_ssi_fields.get(field_name)
            if not expected_val:
                continue
            if actual_val is None:
                continue  # not provided on confirmation file; approved SSI remains on record
            if norm_fn(actual_val) != norm_fn(expected_val):
                checks.append(_check(f"SSI_{field_name.upper()}_MISMATCH", field_name, "FAIL",
                                     f"Broker {field_name} conflicts with approved SSI v{selected_ssi.version}.",
                                     expected=expected_val, actual=actual_val))
            else:
                checks.append(_check(f"SSI_{field_name.upper()}_OK", field_name, "PASS",
                                     f"Broker {field_name} matches approved SSI v{selected_ssi.version}.",
                                     expected=expected_val, actual=actual_val, severity="info"))

    blocking_reasons = [c["message"] for c in checks if c["status"] == "FAIL"]
    readiness = "READY" if not blocking_reasons else "BLOCKED"

    latest = db.scalar(select(SettlementAssessment).where(
        SettlementAssessment.result_id == result.id
    ).order_by(SettlementAssessment.version.desc()).limit(1))
    actual_status = actual_settlement_status or (latest.actual_settlement_status if latest else "NOT_SETTLED")
    if actual_status not in ACTUAL_STATUSES:
        raise invalid(f"actual_settlement_status must be one of {ACTUAL_STATUSES}")
    if actual_settlement_status == "SETTLED" and readiness != "READY":
        raise conflict("Cannot mark actual settlement as SETTLED while settlement readiness is BLOCKED")

    active_rules = db.scalar(select(RuleSet).order_by(RuleSet.version.desc()).limit(1))
    rule_version = active_rules.version if active_rules else (batch.rule_version if batch else 1)
    summary = (f"Settlement READY (actual settlement: {actual_status}); all SSI, identity, date and calendar checks passed."
               if readiness == "READY"
               else f"Settlement BLOCKED ({len(blocking_reasons)} issue(s); actual settlement: {actual_status}): "
               + "; ".join(blocking_reasons))

    input_hash = _hash({
        "result_id": result.id, "readiness": readiness, "actual": actual_status,
        "ssi_id": selected_ssi.id if selected_ssi else None,
        "ssi_version": selected_ssi.version if selected_ssi else None,
        "cal_id": cal.id if cal else None,
        "cal_version": cal.version if cal else None,
        "rule_version": rule_version, "checks": checks,
    })

    if not persist:
        return {
            "id": latest.id if latest and latest.input_hash == input_hash else None,
            "result_id": result.id, "case_id": case.id if case else None,
            "version": latest.version if latest else 0,
            "readiness_status": readiness,
            "actual_settlement_status": actual_status,
            "ssi_id": selected_ssi.id if selected_ssi else None,
            "ssi_version": selected_ssi.version if selected_ssi else None,
            "calendar_id": cal.id if cal else None,
            "calendar_version": cal.version if cal else None,
            "rule_version": rule_version,
            "checks": checks, "blocking_reasons": blocking_reasons,
            "summary": summary, "input_hash": input_hash,
            "no_real_settlement_note": "No real transfer of funds or securities is performed or implied.",
        }

    if latest and latest.input_hash == input_hash:
        return serialize_assessment(latest)

    version = (latest.version if latest else 0) + 1
    row = SettlementAssessment(
        id=uid(), result_id=result.id, case_id=case.id if case else None,
        version=version, readiness_status=readiness, actual_settlement_status=actual_status,
        ssi_id=selected_ssi.id if selected_ssi else None,
        ssi_version=selected_ssi.version if selected_ssi else None,
        calendar_id=cal.id if cal else None,
        calendar_version=cal.version if cal else None,
        rule_version=rule_version, checks=checks, blocking_reasons=blocking_reasons,
        summary=summary, input_hash=input_hash,
        evaluated_by=user.id if user else None, evaluated_at=now(),
    )
    db.add(row)
    db.flush()
    activity.emit(
        db, actor_id=user.id if user else None,
        case_id=case.id if case else None, batch_id=result.batch_id,
        stage="SETTLEMENT_VALIDATION",
        event_type="SETTLEMENT_READY" if readiness == "READY" else "SETTLEMENT_BLOCKED",
        status="DONE" if readiness == "READY" else "BLOCKED",
        message=summary[:500],
        dedup_key=f"settlement:{result.id}:v{version}",
        related_type="settlement_assessment", related_id=row.id,
        details={"readiness_status": readiness, "actual_settlement_status": actual_status,
                 "blocker_count": len(blocking_reasons)},
    )
    audit.record(db, user, "settlement.assess", "settlement_assessment", row.id,
                 result_id=result.id, version=version, readiness=readiness,
                 actual_settlement_status=actual_status, blockers=len(blocking_reasons))
    db.commit()
    return serialize_assessment(row)


def serialize_assessment(row: SettlementAssessment) -> dict:
    return {
        "id": row.id, "result_id": row.result_id, "case_id": row.case_id,
        "version": row.version, "readiness_status": row.readiness_status,
        "actual_settlement_status": row.actual_settlement_status,
        "ssi_id": row.ssi_id, "ssi_version": row.ssi_version,
        "calendar_id": row.calendar_id, "calendar_version": row.calendar_version,
        "rule_version": row.rule_version, "checks": row.checks,
        "blocking_reasons": row.blocking_reasons, "summary": row.summary,
        "input_hash": row.input_hash, "evaluated_by": row.evaluated_by,
        "evaluated_at": row.evaluated_at.isoformat(),
        "no_real_settlement_note": "No real transfer of funds or securities is performed or implied.",
    }


def latest_assessment(db: Session, result_id: str) -> SettlementAssessment | None:
    return db.scalar(select(SettlementAssessment).where(
        SettlementAssessment.result_id == result_id
    ).order_by(SettlementAssessment.version.desc()).limit(1))


def history(db: Session, result_id: str) -> list[dict]:
    rows = db.scalars(select(SettlementAssessment).where(
        SettlementAssessment.result_id == result_id
    ).order_by(SettlementAssessment.version.desc())).all()
    return [serialize_assessment(r) for r in rows]


def summary(db: Session, batch_id: str | None = None) -> dict:
    query = select(Result)
    if batch_id:
        query = query.where(Result.batch_id == batch_id)
    results = list(db.scalars(query))
    ready = blocked = unassessed = zero_diff_blocked = settled = 0
    blocker_codes: dict[str, int] = {}
    for res in results:
        latest = latest_assessment(db, res.id)
        if not latest:
            unassessed += 1
            continue
        if latest.readiness_status == "READY":
            ready += 1
        else:
            blocked += 1
            if res.exposure is not None and res.exposure == 0:
                zero_diff_blocked += 1
            for chk in latest.checks:
                if chk.get("status") == "FAIL":
                    code = chk.get("code", "UNKNOWN")
                    blocker_codes[code] = blocker_codes.get(code, 0) + 1
        if latest.actual_settlement_status == "SETTLED":
            settled += 1
    return {
        "batch_id": batch_id, "total_results": len(results),
        "readiness": {"READY": ready, "BLOCKED": blocked, "UNASSESSED": unassessed},
        "zero_difference_but_blocked": zero_diff_blocked,
        "actual_settled_count": settled,
        "blocker_breakdown": [{"code": k, "count": v}
                              for k, v in sorted(blocker_codes.items(), key=lambda x: -x[1])],
        "no_real_settlement_note": "Readiness is tracked separately from actual settlement.",
    }
