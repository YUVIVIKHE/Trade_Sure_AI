"""Extraction + standardisation + OCR trust checks + document classification."""
import re

from ..engine.normalize import Issue, Normalized, normalize
from ..engine.rules import RuleConfig
from ..engine.matching import money

BROKER_CONFIRMATION = "BROKER_CONFIRMATION"
BANK_RECORD = "BANK_RECORD"
SUPPORTING = "SUPPORTING"


def classify(text: str) -> str | None:
    """None when the content does not clearly say what it is: a person must choose."""
    lowered = text.lower()
    broker = bool(re.search(r"\binbound\b|trade confirmation|contract note", lowered))
    bank = bool(re.search(r"\boutbound\b|internal trade record|bank trade record", lowered))
    if broker != bank:
        return BROKER_CONFIRMATION if broker else BANK_RECORD
    return None


def standardize(raw, method: str, aliases: dict, threshold: float) -> Normalized:
    result = normalize(raw.values, aliases)
    if "ocr" not in method or not raw.confidence:
        return result
    for name, score in raw.confidence.items():
        if score < threshold:
            result.issues.append(Issue(name, "LOW_CONFIDENCE",
                                       f"OCR readings disagree on {name} (score {score:.0f}%)", "warning"))
    v = result.values
    if all(v[k] is not None for k in ("quantity", "price", "trade_value")):
        rules = RuleConfig()
        expected = money(v["quantity"] * v["price"], v["currency"], rules)
        if abs(expected - v["trade_value"]) > rules.value_check_tolerance:
            result.issues.append(Issue("trade_value", "OCR_CROSSCHECK",
                                       "Quantity x price does not equal the value read by OCR",
                                       "warning"))
    return result
