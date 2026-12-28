"""Add Phase 16-18 settlement, risk, broker communication, and bulk job tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
num_type = sa.Numeric(precision=28, scale=10)


def upgrade() -> None:
    op.add_column("reconciliation_batches", sa.Column("matching_mode", sa.String(24), nullable=False, server_default="STANDARD"))
    op.add_column("reconciliation_batches", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("reconciliation_batches", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("reconciliation_batches", sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "settlement_calendars",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("market", sa.String(40), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("settlement_cycle_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("weekend_days", json_type, nullable=False),
        sa.Column("holidays", json_type, nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("market", "currency", "version", name="uq_settlement_calendar_version"),
        sa.CheckConstraint("approved_by IS NULL OR approved_by <> created_by", name="ck_calendar_maker_checker"),
    )
    op.create_index("ix_settlement_calendars_market", "settlement_calendars", ["market"])
    op.create_index("ix_settlement_calendars_currency", "settlement_calendars", ["currency"])
    op.create_index("ix_settlement_calendars_status", "settlement_calendars", ["status"])

    op.create_table(
        "settlement_instructions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("family_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("broker_id", sa.String(36), sa.ForeignKey("brokers.id"), nullable=True),
        sa.Column("counterparty", sa.String(200), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("market", sa.String(40), nullable=False, server_default="DEFAULT"),
        sa.Column("security_isin", sa.String(12), nullable=True),
        sa.Column("account_number", sa.String(80), nullable=False),
        sa.Column("beneficiary_name", sa.String(200), nullable=False),
        sa.Column("bic_swift", sa.String(20), nullable=False, server_default=""),
        sa.Column("depository", sa.String(80), nullable=False, server_default=""),
        sa.Column("settlement_cycle_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("family_id", "version", name="uq_ssi_family_version"),
        sa.CheckConstraint("approved_by IS NULL OR approved_by <> created_by", name="ck_ssi_maker_checker"),
    )
    for col in ("family_id", "broker_id", "counterparty", "currency", "market", "security_isin", "status"):
        op.create_index(f"ix_settlement_instructions_{col}", "settlement_instructions", [col])

    op.create_table(
        "settlement_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("result_id", sa.String(36), sa.ForeignKey("reconciliation_results.id"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("readiness_status", sa.String(20), nullable=False),
        sa.Column("actual_settlement_status", sa.String(24), nullable=False, server_default="NOT_SETTLED"),
        sa.Column("ssi_id", sa.String(36), sa.ForeignKey("settlement_instructions.id"), nullable=True),
        sa.Column("ssi_version", sa.Integer(), nullable=True),
        sa.Column("calendar_id", sa.String(36), sa.ForeignKey("settlement_calendars.id"), nullable=True),
        sa.Column("calendar_version", sa.Integer(), nullable=True),
        sa.Column("rule_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("checks", json_type, nullable=False),
        sa.Column("blocking_reasons", json_type, nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("evaluated_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("result_id", "version", name="uq_settlement_assessment_version"),
    )
    for col in ("result_id", "case_id", "readiness_status", "actual_settlement_status", "input_hash", "evaluated_at"):
        op.create_index(f"ix_settlement_assessments_{col}", "settlement_assessments", [col])

    op.create_table(
        "risk_scoring_configs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, unique=True),
        sa.Column("config", json_type, nullable=False),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "risk_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("result_id", sa.String(36), sa.ForeignKey("reconciliation_results.id"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("band", sa.String(12), nullable=False),
        sa.Column("factors", json_type, nullable=False),
        sa.Column("exposure", num_type, nullable=True),
        sa.Column("exposure_currency", sa.String(3), nullable=True),
        sa.Column("deadline_date", sa.Date(), nullable=True),
        sa.Column("case_age_hours", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("settlement_blocked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("failed_reverifications", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("evaluated_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("result_id", "version", name="uq_risk_assessment_version"),
    )
    for col in ("result_id", "case_id", "score", "band", "input_hash", "evaluated_at"):
        op.create_index(f"ix_risk_assessments_{col}", "risk_assessments", [col])

    op.create_table(
        "broker_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("channel", sa.String(12), nullable=False, server_default="SANDBOX"),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=True),
        sa.Column("result_id", sa.String(36), sa.ForeignKey("reconciliation_results.id"), nullable=True),
        sa.Column("draft_id", sa.String(36), sa.ForeignKey("email_drafts.id"), nullable=True),
        sa.Column("broker_id", sa.String(36), sa.ForeignKey("brokers.id"), nullable=True),
        sa.Column("message_id", sa.String(255), nullable=False, unique=True),
        sa.Column("in_reply_to", sa.String(255), nullable=True),
        sa.Column("thread_key", sa.String(120), nullable=True),
        sa.Column("from_address", sa.String(254), nullable=False, server_default=""),
        sa.Column("to_address", sa.String(254), nullable=False, server_default=""),
        sa.Column("subject", sa.String(300), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("attachments", json_type, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("dedup_hash", sa.String(64), nullable=False),
        sa.Column("correlation_status", sa.String(20), nullable=False, server_default="NOT_APPLICABLE"),
        sa.Column("correlation_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("approval_requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_comment", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "approved_by IS NULL OR approval_requested_by IS NULL OR approved_by <> approval_requested_by",
            name="ck_broker_msg_maker_checker",
        ),
    )
    for col in ("direction", "case_id", "result_id", "broker_id", "in_reply_to", "thread_key", "status", "dedup_hash", "correlation_status", "created_at"):
        op.create_index(f"ix_broker_messages_{col}", "broker_messages", [col])

    op.create_table(
        "bulk_import_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, server_default="Bulk import"),
        sa.Column("status", sa.String(20), nullable=False, server_default="QUEUED"),
        sa.Column("idempotency_key", sa.String(100), nullable=True, unique=True),
        sa.Column("total_files", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_files", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_files", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_files", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_files", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items", json_type, nullable=False),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("reconciliation_batches.id"), nullable=True),
        sa.Column("auto_reconcile", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("matching_mode", sa.String(24), nullable=False, server_default="STANDARD"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("status", "batch_id", "created_at"):
        op.create_index(f"ix_bulk_import_jobs_{col}", "bulk_import_jobs", [col])


def downgrade() -> None:
    for table in (
        "bulk_import_jobs", "broker_messages", "risk_assessments", "risk_scoring_configs",
        "settlement_assessments", "settlement_instructions", "settlement_calendars",
    ):
        op.drop_table(table)
    for col in ("progress_pct", "max_attempts", "attempts", "matching_mode"):
        op.drop_column("reconciliation_batches", col)
