"""Configurable reconciliation and risk rules.

The 0.01 price tolerance and the INR 50,000 high-priority threshold come from the
acceptance workbook ("What to Compare"). Score points are DEMONSTRATION defaults and
must be replaced with approved business values before production use.
"""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

COMPARABLE = ("trade_date", "settlement_date", "side", "isin", "quantity", "price",
              "currency", "counterparty")
Priority = Literal["HIGH", "MEDIUM", "LOW"]


class FieldRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["exact", "tolerance", "ignore"] = "exact"
    tolerance: Decimal | None = Field(default=None, ge=0)


def _default_fields() -> dict[str, FieldRule]:
    fields = {name: FieldRule() for name in COMPARABLE}
    fields["price"] = FieldRule(mode="tolerance", tolerance=Decimal("0.01"))
    return fields


class RuleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: dict[str, FieldRule] = Field(default_factory=_default_fields)
    value_check_tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)
    currency_decimals: dict[str, int] = Field(default_factory=lambda: {"JPY": 0, "KWD": 3, "BHD": 3})
    high_value_threshold: dict[str, Decimal] = Field(default_factory=lambda: {"INR": Decimal("50000")})
    high_priority_fields: list[str] = Field(default_factory=lambda: ["isin", "side", "currency"])
    mismatch_priority: Priority = "MEDIUM"
    missing_priority: Priority = "HIGH"
    duplicate_priority: Priority = "LOW"
    conflict_priority: Priority = "HIGH"
    review_priority: Priority = "MEDIUM"
    # demonstration settings
    scores: dict[str, int] = Field(default_factory=lambda: {
        "isin": 40, "side": 40, "currency": 35, "quantity": 30, "price": 20,
        "settlement_date": 20, "trade_date": 15, "counterparty": 15,
        "high_value": 30, "missing": 60, "duplicate": 10, "conflict": 50,
        "value_inconsistent": 20, "review": 10, "error": 30})

    @model_validator(mode="after")
    def _check(self):
        unknown = set(self.fields) - set(COMPARABLE)
        if unknown or set(COMPARABLE) - set(self.fields):
            raise ValueError(f"fields must be exactly {COMPARABLE}")
        for name, rule in self.fields.items():
            if rule.mode == "tolerance":
                if name not in ("price", "quantity"):
                    raise ValueError(f"tolerance is only allowed for price and quantity, not {name}")
                if rule.tolerance is None:
                    raise ValueError(f"{name}: tolerance mode needs a tolerance")
        return self
