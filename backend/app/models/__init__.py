import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (JSON, BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Index,
                        Numeric, String, Text, UniqueConstraint, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.db import Base

Num = Numeric(28, 10)
Json = JSON().with_variant(JSONB, "postgresql")


def uid() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


def pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=uid)


def ts(**kw) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=now, **kw)


def fk(target: str, **kw) -> Mapped:
    return mapped_column(String(36), ForeignKey(target), **kw)


class Role(Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    permissions: Mapped[list] = mapped_column(Json)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), ForeignKey("roles.name"))
    is_active: Mapped[bool] = mapped_column(default=True)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts()


class UserRoleGrant(Base):
    """A human's explicitly granted operational workspace roles."""
    __tablename__ = "user_role_grants"
    user_id: Mapped[str] = fk("users.id", primary_key=True)
    role_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    granted_by: Mapped[str | None] = fk("users.id")
    granted_at: Mapped[datetime] = ts()


class AuthSession(Base):
    """Per-login active role, keyed to the rotating refresh-token family."""
    __tablename__ = "auth_sessions"
    family_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = fk("users.id", index=True)
    active_role: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[datetime] = ts(onupdate=now)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = fk("users.id", index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    family_id: Mapped[str] = mapped_column(String(36), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(default=False)


class Broker(Base):
    __tablename__ = "brokers"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(200), unique=True)
    email: Mapped[str | None] = mapped_column(String(254))
    aliases: Mapped[list] = mapped_column(Json, default=list)
    is_active: Mapped[bool] = mapped_column(default=True)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = pk()
    filename: Mapped[str] = mapped_column(String(255))
    extension: Mapped[str] = mapped_column(String(8))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(300))
    declared_type: Mapped[str | None] = mapped_column(String(30))
    doc_type: Mapped[str | None] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(24), default="QUEUED", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str | None] = mapped_column(String(40))
    page_count: Mapped[int | None]
    warnings: Mapped[list] = mapped_column(Json, default=list)
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_by: Mapped[str] = fk("users.id")
    uploaded_at: Mapped[datetime] = ts(index=True)
    __table_args__ = (Index("uq_documents_sha256_live", "sha256", unique=True,
                            postgresql_where=text("status <> 'FAILED'")),)


class ProcessingJob(Base):
    """One row per processing stage per attempt."""
    __tablename__ = "document_processing_jobs"
    id: Mapped[str] = pk()
    document_id: Mapped[str] = fk("documents.id", index=True)
    attempt: Mapped[int]
    stage: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(12))
    message: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = ts()


class Trade(Base):
    """Inbound (broker) and outbound (bank) records; `direction` separates them."""
    __tablename__ = "trades"
    id: Mapped[str] = pk()
    document_id: Mapped[str] = fk("documents.id", index=True)
    direction: Mapped[str | None] = mapped_column(String(8), index=True)
    row_no: Mapped[int]
    page: Mapped[int] = mapped_column(default=1)
    trade_ref: Mapped[str | None] = mapped_column(String(64), index=True)
    trade_date: Mapped[date | None] = mapped_column(Date, index=True)
    settlement_date: Mapped[date | None] = mapped_column(Date)
    side: Mapped[str | None] = mapped_column(String(4))
    stock: Mapped[str | None] = mapped_column(String(200))
    isin: Mapped[str | None] = mapped_column(String(12), index=True)
    quantity: Mapped[Decimal | None] = mapped_column(Num)
    price: Mapped[Decimal | None] = mapped_column(Num)
    currency: Mapped[str | None] = mapped_column(String(3))
    trade_value: Mapped[Decimal | None] = mapped_column(Num)
    counterparty: Mapped[str | None] = mapped_column(String(200))
    raw: Mapped[dict] = mapped_column(Json)  # values exactly as extracted; never updated
    confidence: Mapped[dict] = mapped_column(Json, default=dict)
    issues: Mapped[list] = mapped_column(Json, default=list)
    validation_status: Mapped[str] = mapped_column(String(14))
    duplicate_indicator: Mapped[bool] = mapped_column(default=False)
    excluded: Mapped[bool] = mapped_column(default=False)
    revision: Mapped[int] = mapped_column(default=1)
    processed_at: Mapped[datetime] = ts()
    document: Mapped[Document] = relationship()
    __table_args__ = (UniqueConstraint("document_id", "row_no", "page"),)


class TradeCorrection(Base):
    __tablename__ = "trade_corrections"
    id: Mapped[str] = pk()
    trade_id: Mapped[str] = fk("trades.id", index=True)
    field: Mapped[str] = mapped_column(String(30))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(10))  # REVIEW | AMENDMENT
    user_id: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()


class RuleSet(Base):
    __tablename__ = "reconciliation_rules"
    id: Mapped[str] = pk()
    version: Mapped[int] = mapped_column(unique=True)
    config: Mapped[dict] = mapped_column(Json)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str | None] = fk("users.id")
    created_at: Mapped[datetime] = ts()


class Batch(Base):
    __tablename__ = "reconciliation_batches"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(12), default="QUEUED", index=True)
    rule_version: Mapped[int]
    rule_snapshot: Mapped[dict] = mapped_column(Json)
    engine_version: Mapped[str] = mapped_column(String(10))
    inbound_document_ids: Mapped[list] = mapped_column(Json)
    outbound_document_ids: Mapped[list] = mapped_column(Json)
    summary: Mapped[dict | None] = mapped_column(Json)
    error: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_by: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts(index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Result(Base):
    """Immutable once written (enforced by a database trigger)."""
    __tablename__ = "reconciliation_results"
    id: Mapped[str] = pk()
    batch_id: Mapped[str] = fk("reconciliation_batches.id", index=True)
    position: Mapped[int]
    trade_ref: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    stock: Mapped[str | None] = mapped_column(String(200))
    counterparty: Mapped[str | None] = mapped_column(String(200), index=True)
    trade_date: Mapped[date | None] = mapped_column(Date, index=True)
    bank_trade_id: Mapped[str | None] = fk("trades.id", index=True)
    broker_trade_id: Mapped[str | None] = fk("trades.id", index=True)
    bank_snapshot: Mapped[dict | None] = mapped_column(Json)
    broker_snapshot: Mapped[dict | None] = mapped_column(Json)
    differences: Mapped[list] = mapped_column(Json)
    financial_flags: Mapped[list] = mapped_column(Json)
    exposure: Mapped[Decimal | None] = mapped_column(Num)
    exposure_currency: Mapped[str | None] = mapped_column(String(3))
    priority: Mapped[str | None] = mapped_column(String(6), index=True)
    risk_score: Mapped[int]
    triggered_rules: Mapped[list] = mapped_column(Json)
    explanation: Mapped[str] = mapped_column(Text)
    suggested_action: Mapped[str] = mapped_column(Text)
    related_trade_ids: Mapped[list] = mapped_column(Json)
    __table_args__ = (UniqueConstraint("batch_id", "position"),)


class Case(Base):
    """Workflow state of one exception; the result itself never changes."""
    __tablename__ = "workflow_cases"
    id: Mapped[str] = pk()
    result_id: Mapped[str] = fk("reconciliation_results.id", unique=True)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", index=True)
    assignee_id: Mapped[str | None] = fk("users.id", index=True)
    resolution_notes: Mapped[str] = mapped_column(Text, default="")
    reverification: Mapped[dict | None] = mapped_column(Json)
    approved_action_id: Mapped[str | None] = mapped_column(String(36))
    updated_at: Mapped[datetime] = ts(onupdate=now)
    result: Mapped[Result] = relationship()


class CaseEvent(Base):
    __tablename__ = "case_events"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    user_id: Mapped[str | None] = fk("users.id")
    kind: Mapped[str] = mapped_column(String(24))
    message: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = ts()


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[str] = pk()
    number: Mapped[int] = mapped_column(BigInteger, unique=True)
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    trade_ref: Mapped[str] = mapped_column(String(64), index=True)
    category: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(6))
    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)
    assignee_id: Mapped[str | None] = fk("users.id")
    due_date: Mapped[date | None] = mapped_column(Date)
    resolution_notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()


class Attachment(Base):
    __tablename__ = "ticket_attachments"
    id: Mapped[str] = pk()
    ticket_id: Mapped[str] = fk("tickets.id", index=True)
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int]
    storage_key: Mapped[str] = mapped_column(String(300))
    uploaded_by: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()


class EmailDraft(Base):
    __tablename__ = "email_drafts"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    to_address: Mapped[str] = mapped_column(String(254), default="")
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(8), default="DRAFT")
    created_by: Mapped[str] = fk("users.id")
    updated_at: Mapped[datetime] = ts(onupdate=now)
    sent_by: Mapped[str | None] = fk("users.id")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Approval(Base):
    __tablename__ = "approval_requests"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    kind: Mapped[str] = mapped_column(String(20))
    payload: Mapped[dict] = mapped_column(Json)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", index=True)
    requested_by: Mapped[str] = fk("users.id")
    requested_at: Mapped[datetime] = ts()
    decided_by: Mapped[str | None] = fk("users.id")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_comment: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("decided_by IS NULL OR decided_by <> requested_by", name="ck_maker_checker"),
        Index("uq_one_pending_approval", "case_id", unique=True,
              postgresql_where=text("status = 'PENDING'")),
    )


class Amendment(Base):
    """An immutable link from a case to a newly extracted broker document row."""
    __tablename__ = "case_amendments"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    target_trade_id: Mapped[str] = fk("trades.id", index=True)
    document_id: Mapped[str] = fk("documents.id", index=True)
    source_trade_id: Mapped[str] = fk("trades.id", index=True)
    evidence_snapshot: Mapped[dict] = mapped_column(Json)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="LINKED")
    created_by: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()
    __table_args__ = (UniqueConstraint("case_id", "document_id", "source_trade_id"),)


class AiAnalysis(Base):
    __tablename__ = "ai_analyses"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    model: Mapped[str] = mapped_column(String(80))
    output: Mapped[dict] = mapped_column(Json)
    sources: Mapped[list] = mapped_column(Json)
    created_by: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()


class InvestigationRun(Base):
    """Immutable evidence snapshot and lifecycle for a bounded local investigation."""
    __tablename__ = "investigation_runs"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("workflow_cases.id", index=True)
    requested_by: Mapped[str] = fk("users.id")
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    execution_mode: Mapped[str] = mapped_column(String(32), default="LOCAL_RULES")
    evidence_hash: Mapped[str] = mapped_column(String(64), index=True)
    evidence_snapshot: Mapped[dict] = mapped_column(Json)
    recommendation: Mapped[dict | None] = mapped_column(Json)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = ts(index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("uq_investigation_case_snapshot", "case_id", "evidence_hash", unique=True,
                            postgresql_where=text("status IN ('QUEUED','RUNNING','COMPLETED','NEEDS_HUMAN_REVIEW')"),
                            sqlite_where=text("status IN ('QUEUED','RUNNING','COMPLETED','NEEDS_HUMAN_REVIEW')")),)


class AgentExecution(Base):
    """One durable agent attempt; retries add rows and preserve prior evidence."""
    __tablename__ = "agent_executions"
    id: Mapped[str] = pk()
    run_id: Mapped[str] = fk("investigation_runs.id", index=True)
    agent_key: Mapped[str] = mapped_column(String(40), index=True)
    attempt: Mapped[int]
    status: Mapped[str] = mapped_column(String(24), index=True)
    execution_mode: Mapped[str] = mapped_column(String(32), default="LOCAL_RULES")
    dependencies: Mapped[list] = mapped_column(Json, default=list)
    tool_summaries: Mapped[list] = mapped_column(Json, default=list)
    result: Mapped[dict | None] = mapped_column(Json)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("run_id", "agent_key", "attempt"),)


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (Index("uq_knowledge_file_sha256", "sha256", unique=True,
                            postgresql_where=text("sha256 <> ''"),
                            sqlite_where=text("sha256 <> ''")),)
    id: Mapped[str] = pk()
    family_id: Mapped[str] = mapped_column(String(36), index=True, default=uid)
    document_code: Mapped[str] = mapped_column(String(80), default="")
    conflict_group: Mapped[str] = mapped_column(String(80), default="")
    version: Mapped[int] = mapped_column(default=1)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    issuer: Mapped[str] = mapped_column(String(200), default="Fictional demonstration source")
    source_reference: Mapped[str] = mapped_column(String(500), default="")
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    storage_key: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(32), default="READY_FOR_REVIEW", index=True)
    review_status: Mapped[str] = mapped_column(String(24), default="PENDING")
    approval_status: Mapped[str] = mapped_column(String(24), default="PENDING")
    uploaded_at: Mapped[datetime] = ts()
    uploaded_by: Mapped[str] = fk("users.id")
    approved_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexing_mode: Mapped[str] = mapped_column(String(24), default="KEYWORD_FALLBACK")
    processing_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = ts()


class Chunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (Index("ix_document_chunks_text_fts",
                            text("to_tsvector('english', text)"), postgresql_using="gin"),)
    id: Mapped[str] = pk()
    knowledge_document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int]
    position: Mapped[int] = mapped_column(default=0)
    source_location: Mapped[str] = mapped_column(String(200), default="")
    heading: Mapped[str] = mapped_column(String(300), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    chunk_metadata: Mapped[dict] = mapped_column("metadata_json", Json, default=dict)
    text: Mapped[str] = mapped_column(Text)


class KnowledgeEmbedding(Base):
    """Bounded portable vector adapter; JSON storage can migrate to pgvector."""
    __tablename__ = "knowledge_embeddings"
    id: Mapped[str] = pk()
    chunk_id: Mapped[str] = mapped_column(String(36), ForeignKey("document_chunks.id", ondelete="CASCADE"), index=True)
    knowledge_document_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True)
    document_version: Mapped[int]
    model_id: Mapped[str] = mapped_column(String(200))
    dimension: Mapped[int]
    vector: Mapped[list] = mapped_column(Json)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (UniqueConstraint("chunk_id", "model_id", name="uq_knowledge_embedding_model"),)


class EvidencePassportSnapshot(Base):
    """Immutable finalized view of existing trade evidence and its integrity manifest."""
    __tablename__ = "evidence_passport_snapshots"
    id: Mapped[str] = pk()
    result_id: Mapped[str] = fk("reconciliation_results.id", index=True)
    case_id: Mapped[str | None] = fk("workflow_cases.id", index=True)
    version: Mapped[int]
    schema_version: Mapped[str] = mapped_column(String(12), default="2.0")
    outcome: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(Json)
    manifest: Mapped[dict] = mapped_column(Json)
    manifest_sha256: Mapped[str] = mapped_column(String(64), index=True)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str | None] = fk("users.id")
    created_at: Mapped[datetime] = ts(index=True)
    __table_args__ = (UniqueConstraint("result_id", "version", name="uq_passport_snapshot_version"),)


class AuditLog(Base):
    """Append only (enforced by a database trigger)."""
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = ts(index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), index=True)
    user_email: Mapped[str | None] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64), index=True)
    details: Mapped[dict] = mapped_column(Json, default=dict)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))


class WorkflowEvent(Base):
    """Persisted observable lifecycle event; never contains model reasoning."""
    __tablename__ = "workflow_events"
    id: Mapped[str] = pk()
    case_id: Mapped[str | None] = fk("workflow_cases.id", index=True)
    document_id: Mapped[str | None] = fk("documents.id", index=True)
    batch_id: Mapped[str | None] = fk("reconciliation_batches.id", index=True)
    actor_id: Mapped[str | None] = fk("users.id", index=True)
    stage: Mapped[str] = mapped_column(String(32), index=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    message: Mapped[str] = mapped_column(Text)
    related_type: Mapped[str | None] = mapped_column(String(32))
    related_id: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int | None]
    dedup_key: Mapped[str] = mapped_column(String(180), unique=True)
    details: Mapped[dict] = mapped_column(Json, default=dict)
    at: Mapped[datetime] = ts(index=True)
