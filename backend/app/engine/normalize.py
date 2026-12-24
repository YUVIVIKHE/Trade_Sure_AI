"""Turns raw source values into canonical ones without guessing or rounding."""
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

FIELDS = ("trade_ref", "trade_date", "settlement_date", "side", "stock", "isin",
          "quantity", "price", "currency", "trade_value", "counterparty")
REQUIRED = ("trade_ref", "trade_date", "settlement_date", "side", "isin",
            "quantity", "price", "currency", "counterparty")
DATE_FIELDS = ("trade_date", "settlement_date")
DECIMAL_FIELDS = ("quantity", "price", "trade_value")

VALID, NEEDS_REVIEW, INVALID = "VALID", "NEEDS_REVIEW", "INVALID"


@dataclass
class Issue:
    field: str
    code: str
    message: str
    severity: str  # "error" or "warning"

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Normalized:
    values: dict
    issues: list[Issue] = field(default_factory=list)

    @property
    def status(self) -> str:
        if any(i.severity == "error" for i in self.issues):
            return INVALID
        return NEEDS_REVIEW if self.issues else VALID


def _text(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""


def parse_date(value) -> tuple[date | None, str | None]:
    """Returns (date, warning). Raises ValueError when unreadable."""
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    text = _text(value)
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%d-%b-%Y", "%d %b %Y", "%d %B %Y",
                "%d-%b-%y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date(), None
        except ValueError:
            pass
    match = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", text)
    if match:
        day, month, year = map(int, match.groups())
        warning = None
        if day <= 12 and month <= 12 and day != month:
            warning = f"'{text}' could be day-first or month-first; read as day-first"
        return date(year, month, day), warning
    raise ValueError(f"unrecognised date '{text}'")


def parse_decimal(value) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, float):
        # repr gives the shortest text that round-trips, e.g. 400.004
        number = Decimal(repr(value))
    else:
        text = _text(value).replace(" ", "")
        text = re.sub(r"^(INR|USD|EUR|GBP|Rs\.?|₹|\$)", "", text, flags=re.I)
        # commas are accepted only as thousands / lakh separators
        if "," in text:
            if not re.fullmatch(r"-?\d{1,3}(,\d{2,3})*,\d{3}(\.\d+)?", text):
                raise ValueError(f"ambiguous number '{value}'")
            text = text.replace(",", "")
        try:
            number = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError(f"not a number '{value}'") from exc
    if not number.is_finite():
        raise ValueError(f"not a finite number '{value}'")
    # limits of NUMERIC(28,10): refuse rather than let the database round
    if -number.as_tuple().exponent > 10 and number != number.quantize(Decimal("1e-10")):
        raise ValueError(f"more than 10 decimal places '{value}'")
    if abs(number) >= Decimal("1e18"):
        raise ValueError(f"number too large '{value}'")
    return number


_SIDES = {"BUY": "BUY", "B": "BUY", "BOUGHT": "BUY", "PURCHASE": "BUY",
          "SELL": "SELL", "S": "SELL", "SOLD": "SELL", "SALE": "SELL"}
_CURRENCIES = {"INR": "INR", "RS": "INR", "RS.": "INR", "₹": "INR", "USD": "USD", "US$": "USD",
               "EUR": "EUR", "€": "EUR", "GBP": "GBP", "£": "GBP"}


def isin_check_digit_ok(isin: str) -> bool:
    digits = "".join(str(int(c, 36)) for c in isin)
    total = 0
    for index, char in enumerate(reversed(digits)):
        n = int(char) * (2 if index % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def normalize(raw: dict, aliases: dict[str, str] | None = None) -> Normalized:
    """`aliases` maps a lower-cased counterparty spelling to its configured name."""
    values: dict = {name: None for name in FIELDS}
    result = Normalized(values)

    def issue(name, code, message, severity="error"):
        result.issues.append(Issue(name, code, message, severity))

    for name in FIELDS:
        value = raw.get(name)
        if value is None or _text(value) == "":
            if name in REQUIRED:
                issue(name, "MISSING", f"{name} is missing")
            elif name == "trade_value":
                issue(name, "MISSING", "trade_value is missing", "warning")
            continue
        try:
            if name in DATE_FIELDS:
                values[name], warning = parse_date(value)
                if warning:
                    issue(name, "AMBIGUOUS_DATE", warning, "warning")
            elif name in DECIMAL_FIELDS:
                number = parse_decimal(value)
                if number <= 0:
                    raise ValueError(f"{name} must be greater than zero")
                values[name] = number
            elif name == "side":
                values[name] = _SIDES[_text(value).upper()]
            elif name == "currency":
                text = _text(value).upper()
                if text in _CURRENCIES:
                    values[name] = _CURRENCIES[text]
                elif re.fullmatch(r"[A-Z]{3}", text):
                    values[name] = text
                else:
                    raise ValueError(f"unknown currency '{value}'")
            elif name == "isin":
                isin = _text(value).replace(" ", "").upper()
                if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
                    raise ValueError(f"'{value}' is not a valid ISIN format")
                values[name] = isin
                if not isin_check_digit_ok(isin):
                    issue(name, "ISIN_CHECKSUM", f"ISIN {isin} fails its check digit", "warning")
            elif name == "trade_ref":
                values[name] = _text(value).upper()[:64]
            else:
                text = _text(value)[:200]
                if name == "counterparty" and aliases:
                    text = aliases.get(text.lower(), text)
                values[name] = text
        except KeyError:
            issue(name, "INVALID", f"unrecognised {name} '{value}'")
        except ValueError as exc:
            issue(name, "INVALID", str(exc))
    return result
