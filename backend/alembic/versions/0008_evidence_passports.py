"""Add immutable finalized Evidence Passport snapshots."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "evidence_passport_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("result_id", sa.String(36), sa.ForeignKey("reconciliation_results.id"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(12), nullable=False, server_default="2.0"),
        sa.Column("outcome", sa.String(40), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("manifest", json_type, nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("result_id", "version", name="uq_passport_snapshot_version"),
    )
    op.create_index("ix_evidence_passport_snapshots_result_id", "evidence_passport_snapshots", ["result_id"])
    op.create_index("ix_evidence_passport_snapshots_case_id", "evidence_passport_snapshots", ["case_id"])
    op.create_index("ix_evidence_passport_snapshots_manifest_sha256", "evidence_passport_snapshots", ["manifest_sha256"])
    op.create_index("ix_evidence_passport_snapshots_created_at", "evidence_passport_snapshots", ["created_at"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text("""
            CREATE FUNCTION reject_passport_snapshot_mutation() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'finalized evidence passport snapshots are append-only';
            END;
            $$ LANGUAGE plpgsql
        """))
        bind.execute(sa.text("""
            CREATE TRIGGER trg_passport_snapshots_append_only
            BEFORE UPDATE OR DELETE ON evidence_passport_snapshots
            FOR EACH ROW EXECUTE FUNCTION reject_passport_snapshot_mutation()
        """))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text("DROP TRIGGER IF EXISTS trg_passport_snapshots_append_only ON evidence_passport_snapshots"))
        bind.execute(sa.text("DROP FUNCTION IF EXISTS reject_passport_snapshot_mutation()"))
    op.drop_index("ix_evidence_passport_snapshots_created_at", table_name="evidence_passport_snapshots")
    op.drop_index("ix_evidence_passport_snapshots_manifest_sha256", table_name="evidence_passport_snapshots")
    op.drop_index("ix_evidence_passport_snapshots_case_id", table_name="evidence_passport_snapshots")
    op.drop_index("ix_evidence_passport_snapshots_result_id", table_name="evidence_passport_snapshots")
    op.drop_table("evidence_passport_snapshots")
