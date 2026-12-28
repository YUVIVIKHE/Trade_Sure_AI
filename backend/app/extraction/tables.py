"""Maps table headers from different layouts onto canonical field names."""
import re

from .types import RawRecord

ALIASES = {
    "trade_ref": ("ref", "trade ref", "trade reference", "reference", "trade id", "deal ref"),
    "trade_date": ("trade date", "trade dt", "deal date"),
    "settlement_date": ("settlement date", "settle dt", "settle date", "value date", "settlement dt"),
    "side": ("side", "buy sell", "b s", "direction", "transaction type"),
    "stock": ("stock", "security", "security name", "scrip", "instrument"),
    "isin": ("isin", "isin code"),
    "quantity": ("quantity", "qty", "shares", "units"),
    "price": ("price", "rate", "unit price", "deal price"),
    "currency": ("currency", "ccy", "curr"),
    "trade_value": ("trade value", "value", "amount", "consideration", "gross value"),
    "counterparty": ("counterparty", "broker", "counter party", "broker name"),
}
# Optional SSI/settlement columns preserved verbatim in Trade.raw for Phase 16 validation.
# Kept separate from ALIASES so core header detection (is_header / field_for) stays unchanged.
EXTRA_SSI_ALIASES = {
    "account_number": ("account number", "settlement account", "ssi account", "account no", "account"),
    "beneficiary_name": ("beneficiary name", "beneficiary", "account name"),
    "bic_swift": ("bic swift", "bic", "swift code", "swift"),
    "depository": ("depository", "custodian", "clearing house"),
    "market": ("market", "exchange", "venue"),
}
_LOOKUP = {alias: name for name, aliases in ALIASES.items() for alias in aliases}
_SSI_LOOKUP = {alias: name for name, aliases in EXTRA_SSI_ALIASES.items() for alias in aliases}


def _ssi_field_for(header) -> str | None:
    key = re.sub(r"[^a-z]+", " ", str(header or "").lower()).strip()
    return _SSI_LOOKUP.get(key)


def field_for(header) -> str | None:
    key = re.sub(r"[^a-z]+", " ", str(header or "").lower()).strip()
    return _LOOKUP.get(key)


def header_map(row) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for index, cell in enumerate(row):
        name = field_for(cell)
        if name and name not in mapping.values():
            mapping[index] = name
    return mapping


def is_header(mapping: dict) -> bool:
    return "trade_ref" in mapping.values() and len(mapping) >= 5


def records_from_rows(rows, page=1, confidences=None, mapping=None):
    """Returns (records, mapping). `mapping` carries a header over to later pages."""
    records = []
    ssi_map: dict[int, str] = {}
    for number, row in enumerate(rows):
        found = header_map(row)
        if is_header(found):
            mapping = found
            ssi_map = {}
            for index, cell in enumerate(row):
                ssi_name = _ssi_field_for(cell)
                if ssi_name and ssi_name not in ssi_map.values():
                    ssi_map[index] = ssi_name
            continue
        if mapping is None or all(c is None or str(c).strip() == "" for c in row):
            continue
        values = {name: row[i] if i < len(row) else None for i, name in mapping.items()}
        for i, ssi_name in ssi_map.items():
            if i < len(row) and row[i] is not None and str(row[i]).strip() != "":
                values[ssi_name] = row[i]
        conf = {}
        if confidences:
            conf = {name: confidences[number][i] for i, name in mapping.items()
                    if i < len(confidences[number]) and confidences[number][i] is not None}
        records.append(RawRecord(values, conf, page, number))
    return records, mapping


def record_from_pairs(rows) -> dict | None:
    """A two-column 'label | value' table describing one trade."""
    if not rows or any(len(r) != 2 for r in rows):
        return None
    values = {}
    for label, value in rows:
        name = field_for(label)
        if name:
            values[name] = value
    return values if "trade_ref" in values and len(values) >= 5 else None
