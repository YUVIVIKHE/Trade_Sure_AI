"""Persist seven-agent local investigation runs and attempts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "investigation_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=False),
        sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(100), unique=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("execution_mode", sa.String(32), nullable=False, server_default="LOCAL_RULES"),
        sa.Column("evidence_hash", sa.String(64), nullable=False),
        sa.Column("evidence_snapshot", json_type, nullable=False),
        sa.Column("recommendation", json_type),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_investigation_runs_case_id", "investigation_runs", ["case_id"])
    op.create_index("ix_investigation_runs_status", "investigation_runs", ["status"])
    op.create_index("ix_investigation_runs_evidence_hash", "investigation_runs", ["evidence_hash"])
    op.create_index("ix_investigation_runs_created_at", "investigation_runs", ["created_at"])
    op.create_table(
        "agent_executions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("investigation_runs.id"), nullable=False),
        sa.Column("agent_key", sa.String(40), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("execution_mode", sa.String(32), nullable=False, server_default="LOCAL_RULES"),
        sa.Column("dependencies", json_type, nullable=False),
        sa.Column("tool_summaries", json_type, nullable=False),
        sa.Column("result", json_type),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("run_id", "agent_key", "attempt", name="uq_agent_execution_attempt"),
    )
    op.create_index("ix_agent_executions_run_id", "agent_executions", ["run_id"])
    op.create_index("ix_agent_executions_agent_key", "agent_executions", ["agent_key"])
    op.create_index("ix_agent_executions_status", "agent_executions", ["status"])


def downgrade() -> None:
    op.drop_table("agent_executions")
    op.drop_table("investigation_runs")
