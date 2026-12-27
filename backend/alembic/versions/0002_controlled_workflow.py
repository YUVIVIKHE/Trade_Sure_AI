"""Add optimistic trade versions and controlled amendment evidence."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("workflow_cases", "status", type_=sa.String(length=32),
                    existing_type=sa.String(length=20), existing_nullable=False)
    op.add_column("trades", sa.Column("revision", sa.Integer(), nullable=False,
                                       server_default="1"))
    op.add_column("workflow_cases", sa.Column("reverification", sa.JSON().with_variant(
        postgresql.JSONB(astext_type=sa.Text()), "postgresql"), nullable=True))
    op.add_column("workflow_cases", sa.Column("approved_action_id", sa.String(36), nullable=True))
    op.create_table(
        "case_amendments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=False),
        sa.Column("target_trade_id", sa.String(36), sa.ForeignKey("trades.id"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column("source_trade_id", sa.String(36), sa.ForeignKey("trades.id"), nullable=False),
        sa.Column("evidence_snapshot", sa.JSON().with_variant(
            postgresql.JSONB(astext_type=sa.Text()), "postgresql"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "document_id", "source_trade_id",
                            name="uq_case_amendment_evidence"),
    )
    for column in ("case_id", "target_trade_id", "document_id", "source_trade_id"):
        op.create_index(f"ix_case_amendments_{column}", "case_amendments", [column])


def downgrade() -> None:
    for column in ("case_id", "target_trade_id", "document_id", "source_trade_id"):
        op.drop_index(f"ix_case_amendments_{column}", table_name="case_amendments")
    op.drop_table("case_amendments")
    op.drop_column("workflow_cases", "approved_action_id")
    op.drop_column("workflow_cases", "reverification")
    op.drop_column("trades", "revision")
    op.alter_column("workflow_cases", "status", type_=sa.String(length=20),
                    existing_type=sa.String(length=32), existing_nullable=False)
