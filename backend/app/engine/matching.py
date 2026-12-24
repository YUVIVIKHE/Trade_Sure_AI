"""Authoritative, deterministic trade matching. No AI, database or web code here."""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .normalize import FIELDS, INVALID, NEEDS_REVIEW, VALID
from .rules import COMPARABLE, RuleConfig

MATCHED = "MATCHED"
MISMATCH = "MISMATCH"
DUPLICATE = "DUPLICATE"
MISSING_IN_BANK = "MISSING_IN_BANK"
MISSING_FROM_BROKER = "MISSING_FROM_BROKER"
PENDING_REVIEW = "PENDING_REVIEW"
PROCESSING_ERROR = "PROCESSING_ERROR"
STATUSES = (MATCHED, MISMATCH, DUPLICATE, MISSING_IN_BANK, MISSING_FROM_BROKER,
            PENDING_REVIEW, PROCESSING_ERROR)
ENGINE_VERSION = "1.0"


@dataclass
class Record:
    id: str
    trade_ref: str | None = None
    trade_date: date | None = None
    settlement_date: date | None = None
    side: str | None = None
    stock: str | None = None
    isin: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    currency: str | None = None
    trade_value: Decimal | None = None
    counterparty: str | None = None
    status: str = VALID


@dataclass
class Difference:
    field: str
    bank_value: str | None
    broker_value: str | None
    difference: Decimal | None = None


@dataclass
class Result:
    trade_ref: str
    status: str
    bank: Record | None
    broker: Record | None
    stock: str | None = None
    differences: list[Difference] = field(default_factory=list)
    financial_flags: list[str] = field(default_factory=list)
    exposure: Decimal | None = Decimal("0")  # None: currencies differ, not comparable
    exposure_currency: str | None = None
    priority: str | None = None
    risk_score: int = 0
    triggered_rules: list[str] = field(default_factory=list)
    explanation: str = ""
    suggested_action: str = ""
    related_ids: list[str] = field(default_factory=list)

    @property
    def mismatched_fields(self) -> list[str]:
        return [d.field for d in self.differences]


def money(amount: Decimal, currency: str | None, rules: RuleConfig) -> Decimal:
    places = rules.currency_decimals.get(currency or "", 2)
    return amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def computed_value(record: Record, rules: RuleConfig) -> Decimal | None:
    if record.quantity is None or record.price is None:
        return None
    return money(record.quantity * record.price, record.currency, rules)


def show(value) -> str | None:
    """Plain text without exponent notation or lost digits."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        text = format(value, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return value.isoformat() if isinstance(value, date) else str(value)


def _per_share(amount: Decimal) -> str:
    text = show(amount)
    decimals = len(text.split(".")[1]) if "." in text else 0
    return f"{amount:.2f}" if decimals <= 2 else text


_EXPLAIN = {
    "trade_date": ("Trade dates are different.", "Agree the correct trade date."),
    "settlement_date": ("Settlement dates are different.", "Agree the correct settlement date."),
    "side": ("Buy/Sell direction is opposite.", "Urgent: confirm Buy or Sell with the desk."),
    "isin": ("ISIN shows a different security.", "Urgent: confirm which security was traded."),
    "quantity": ("Broker quantity differs by {n} shares.", "Check order slip for the filled quantity."),
    "price": ("Broker price differs by {n} per share.", "Confirm agreed price with broker."),
    "currency": ("Currency is different.", "Ask broker to resend in the correct currency."),
    "counterparty": ("Counterparty is different.", "Confirm the counterparty with the desk."),
}


def compare_fields(bank: Record, broker: Record, rules: RuleConfig) -> list[Difference]:
    differences = []
    for name in COMPARABLE:
        rule = rules.fields[name]
        if rule.mode == "ignore":
            continue
        ours, theirs = getattr(bank, name), getattr(broker, name)
        delta = None
        if isinstance(ours, Decimal) and isinstance(theirs, Decimal):
            delta = theirs - ours
        if rule.mode == "tolerance" and delta is not None:
            same = abs(delta) <= rule.tolerance
        elif name == "counterparty" and ours and theirs:
            same = ours.casefold() == theirs.casefold()
        else:
            same = ours == theirs
        if not same:
            differences.append(Difference(name, show(ours), show(theirs), delta))
    return differences


def _value_flags(record: Record | None, side: str, rules: RuleConfig) -> list[str]:
    if record is None or record.trade_value is None:
        return []
    expected = computed_value(record, rules)
    if expected is None or abs(expected - record.trade_value) <= rules.value_check_tolerance:
        return []
    return [f"{side} trade value {show(record.trade_value)} does not equal quantity x price "
            f"{show(expected)}"]


def _score(result: Result, rules: RuleConfig) -> None:
    triggered, priorities = [], []
    status = result.status
    if status in (MISSING_IN_BANK, MISSING_FROM_BROKER):
        triggered.append("missing")
        priorities.append(rules.missing_priority)
    elif status == DUPLICATE:
        triggered.append("duplicate")
        priorities.append(rules.duplicate_priority)
    elif status == PENDING_REVIEW:
        triggered.append("conflict" if result.related_ids else "review")
        priorities.append(rules.conflict_priority if result.related_ids else rules.review_priority)
    elif status == PROCESSING_ERROR:
        triggered.append("error")
        priorities.append(rules.review_priority)
    for name in result.mismatched_fields:
        triggered.append(name)
        priorities.append("HIGH" if name in rules.high_priority_fields else rules.mismatch_priority)
    if result.financial_flags:
        triggered.append("value_inconsistent")
        priorities.append(rules.review_priority)
    threshold = rules.high_value_threshold.get(result.exposure_currency or "")
    if threshold is not None and result.exposure and result.exposure >= threshold:
        triggered.append("high_value")
        priorities.append("HIGH")
    result.triggered_rules = triggered
    result.risk_score = min(100, sum(rules.scores.get(t, 0) for t in triggered))
    order = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
    result.priority = max(priorities, key=order.__getitem__) if priorities else None


def _finish(result: Result, rules: RuleConfig) -> Result:
    # display name: our own booking first; ISIN, not the name, identifies the security
    source = result.bank or result.broker
    result.stock = source.stock if source else None
    result.financial_flags = (_value_flags(result.bank, "Bank", rules)
                              + _value_flags(result.broker, "Broker", rules))
    if result.status == MATCHED:
        if result.financial_flags:
            result.status = PENDING_REVIEW
            result.explanation = "Fields agree but the supplied trade value is inconsistent."
            result.suggested_action = "Verify the trade value before confirming."
        else:
            tolerance = rules.fields["price"].tolerance
            note = f" (price within {show(tolerance)})" if tolerance is not None else ""
            result.explanation = f"All fields agree{note}."
            result.suggested_action = "Confirm trade."
    _score(result, rules)
    return result


def _compare(ref: str, bank: Record, broker: Record, rules: RuleConfig) -> Result:
    result = Result(ref, MATCHED, bank, broker)
    if INVALID in (bank.status, broker.status):
        result.status = PROCESSING_ERROR
        result.explanation = "A source record has missing or unreadable fields."
        result.suggested_action = "Correct the extracted record, then run reconciliation again."
        return _finish(result, rules)

    result.differences = compare_fields(bank, broker, rules)
    result.exposure_currency = bank.currency
    if bank.currency != broker.currency:
        result.exposure, result.exposure_currency = None, None
    elif {"quantity", "price"} & set(result.mismatched_fields):
        result.exposure = abs(computed_value(broker, rules) - computed_value(bank, rules))

    if result.differences:
        result.status = MISMATCH
        explanations, actions = [], []
        for diff in result.differences:
            text, action = _EXPLAIN[diff.field]
            if diff.difference is not None:
                amount = abs(diff.difference)
                text = text.format(n=_per_share(amount) if diff.field == "price" else show(amount))
            explanations.append(text)
            actions.append(action)
        result.explanation = " ".join(explanations)
        result.suggested_action = " ".join(actions)

    if NEEDS_REVIEW in (bank.status, broker.status):
        result.status = PENDING_REVIEW
        result.explanation = ("Extraction needs human review before this result can be trusted. "
                              + result.explanation).strip()
        result.suggested_action = "Review the flagged extracted fields, then run again."
    return _finish(result, rules)


def _single(ref: str, record: Record, side: str, rules: RuleConfig) -> Result:
    bank = record if side == "outbound" else None
    broker = record if side == "inbound" else None
    status = MISSING_IN_BANK if side == "inbound" else MISSING_FROM_BROKER
    result = Result(ref, status, bank, broker)
    if record.status == INVALID:
        result.status = PROCESSING_ERROR
        result.explanation = "The source record has missing or unreadable fields."
        result.suggested_action = "Correct the extracted record, then run reconciliation again."
        return _finish(result, rules)
    result.exposure = computed_value(record, rules)
    result.exposure_currency = record.currency
    if side == "inbound":
        result.explanation = "Broker reports a trade that the bank has no record of."
        result.suggested_action = "Check with the trading desk before accepting."
    else:
        result.explanation = "Bank has this trade but the broker sent nothing."
        result.suggested_action = "Request the confirmation from the broker."
    if record.status == NEEDS_REVIEW:
        result.status = PENDING_REVIEW
        result.explanation = "Extraction needs human review. " + result.explanation
    return _finish(result, rules)


def _duplicate(ref: str, record: Record, side: str, first: Record, rules: RuleConfig) -> Result:
    bank = record if side == "outbound" else None
    broker = record if side == "inbound" else None
    result = Result(ref, DUPLICATE, bank, broker, related_ids=[first.id])
    result.exposure_currency = record.currency
    if side == "inbound":
        result.explanation = "Broker sent the same trade twice."
        result.suggested_action = "Ignore the second copy and tell the broker."
    else:
        result.explanation = "Bank records contain the same trade twice."
        result.suggested_action = "Confirm with the desk and cancel the duplicate booking."
    return _finish(result, rules)


def _identical(a: Record, b: Record) -> bool:
    return all(getattr(a, f) == getattr(b, f) for f in FIELDS)


def reconcile(inbound: list[Record], outbound: list[Record],
              rules: RuleConfig | None = None) -> list[Result]:
    """One result per trade reference, plus one per extra identical copy.

    Order follows the broker file, then bank-only trades.
    """
    rules = rules or RuleConfig()
    groups: dict[str, dict[str, list[Record]]] = {}
    orphans: list[Result] = []
    for side, records in (("inbound", inbound), ("outbound", outbound)):
        for record in records:
            if not record.trade_ref:
                result = _single("(no reference)", record, side, rules)
                result.status = PROCESSING_ERROR
                result.explanation = "Record has no trade reference and cannot be paired."
                result.suggested_action = "Correct the extracted record, then run again."
                result.exposure = Decimal("0")
                _score(result, rules)
                orphans.append(result)
                continue
            group = groups.setdefault(record.trade_ref, {"inbound": [], "outbound": []})
            group[side].append(record)

    results: list[Result] = []
    for ref, group in groups.items():
        conflict = [side for side, records in group.items()
                    if any(not _identical(records[0], r) for r in records[1:])]
        if conflict:
            # never pick one of several differing candidates
            everything = group["outbound"] + group["inbound"]
            result = Result(ref, PENDING_REVIEW, None, None,
                            related_ids=[r.id for r in everything])
            result.bank = group["outbound"][0] if len(group["outbound"]) == 1 else None
            result.broker = group["inbound"][0] if len(group["inbound"]) == 1 else None
            result.exposure = None
            names = {"inbound": "broker", "outbound": "bank"}
            result.explanation = (
                f"Several different records share this reference in the "
                f"{' and '.join(names[s] for s in conflict)} data "
                f"({len(group['inbound'])} broker, {len(group['outbound'])} bank).")
            result.suggested_action = ("Exclude the wrong record(s) after checking the source, "
                                       "then run reconciliation again.")
            result.stock = everything[0].stock
            _score(result, rules)
            results.append(result)
            continue
        ours, theirs = group["outbound"], group["inbound"]
        if ours and theirs:
            results.append(_compare(ref, ours[0], theirs[0], rules))
        elif theirs:
            results.append(_single(ref, theirs[0], "inbound", rules))
        else:
            results.append(_single(ref, ours[0], "outbound", rules))
        for side, records in (("inbound", theirs), ("outbound", ours)):
            results.extend(_duplicate(ref, r, side, records[0], rules) for r in records[1:])
    return results + orphans


def summarize(results: list[Result], inbound_count: int, outbound_count: int) -> dict:
    counts = {status: 0 for status in STATUSES}
    priorities = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    exposure: dict[str, Decimal] = {}
    errored = 0
    for r in results:
        counts[r.status] += 1
        if r.priority:
            priorities[r.priority] += 1
        if r.status == PROCESSING_ERROR:
            errored += sum(1 for rec in (r.bank, r.broker) if rec and rec.status == INVALID) or 1
        if r.exposure and r.exposure_currency:
            exposure[r.exposure_currency] = exposure.get(r.exposure_currency, Decimal("0")) + r.exposure
    total = inbound_count + outbound_count
    rate = (Decimal(100) * (total - errored) / total).quantize(Decimal("0.01")) if total else Decimal("0")
    return {
        "total_inbound": inbound_count,
        "total_outbound": outbound_count,
        "total_results": len(results),
        "counts": counts,
        "priorities": priorities,
        "exposure": {k: show(v) for k, v in sorted(exposure.items())},
        "not_comparable": sum(1 for r in results if r.exposure is None),
        "processing_success_rate": show(rate),
    }
