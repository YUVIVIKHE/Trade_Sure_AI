from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(In):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=200)


class UserCreate(In):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=200)
    role: Literal["ADMIN", "OPERATIONS", "APPROVER", "AUDITOR"]


class UserUpdate(In):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Literal["ADMIN", "OPERATIONS", "APPROVER", "AUDITOR"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=200)


class WorkspaceSelect(In):
    role: Literal["ADMIN", "TRADE_OPERATIONS", "RECONCILIATION_SPECIALIST",
                  "EXCEPTION_INVESTIGATOR", "SUPERVISOR", "AUDITOR"]


class RoleGrantsUpdate(In):
    roles: list[Literal["TRADE_OPERATIONS", "RECONCILIATION_SPECIALIST",
                        "EXCEPTION_INVESTIGATOR", "SUPERVISOR", "AUDITOR"]] = Field(
                            max_length=6)


class RolePermissions(In):
    permissions: list[str]


class BrokerIn(In):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None
    aliases: list[str] = Field(default_factory=list, max_length=50)
    is_active: bool = True


class DocumentType(In):
    doc_type: str


class TradeReview(In):
    changes: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(min_length=3, max_length=500)


class BatchCreate(In):
    name: str = Field(default="", max_length=120)
    inbound_document_ids: list[str] = Field(max_length=50)
    outbound_document_ids: list[str] = Field(max_length=50)


class CaseUpdate(In):
    status: str | None = None
    note: str | None = Field(default=None, max_length=4000)


class Assign(In):
    assignee_id: str


class Resolve(In):
    notes: str = Field(min_length=3, max_length=4000)


class ApprovalCreate(In):
    case_id: str
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(min_length=3, max_length=2000)


class AmendmentCreate(In):
    document_id: str
    source_trade_id: str
    reason: str = Field(min_length=3, max_length=2000)


class Decision(In):
    comment: str = Field(min_length=3, max_length=2000)


class TicketCreate(In):
    case_id: str
    description: str | None = Field(default=None, max_length=8000)
    assignee_id: str | None = None
    due_date: date | None = None


class TicketUpdate(In):
    status: str | None = None
    assignee_id: str | None = None
    due_date: date | None = None
    resolution_notes: str | None = Field(default=None, max_length=8000)


class CaseRef(In):
    case_id: str


class EmailGenerate(In):
    case_id: str
    use_ai: bool = False


class EmailUpdate(In):
    to_address: str = Field(max_length=254)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20000)


class SendConfirm(In):
    confirm: Literal[True]


class RulesUpdate(In):
    config: dict[str, Any]
    note: str = Field(min_length=3, max_length=300)


class ResetRequest(In):
    confirm: Literal["RESET"]
