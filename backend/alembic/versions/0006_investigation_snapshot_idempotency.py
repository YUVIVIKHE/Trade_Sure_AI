"""Enforce one active or completed investigation per case evidence snapshot."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("uq_investigation_case_snapshot", "investigation_runs",
                    ["case_id", "evidence_hash"], unique=True,
                    postgresql_where=sa.text("status IN ('QUEUED','RUNNING','COMPLETED','NEEDS_HUMAN_REVIEW')"),
                    sqlite_where=sa.text("status IN ('QUEUED','RUNNING','COMPLETED','NEEDS_HUMAN_REVIEW')"))


def downgrade() -> None:
    op.drop_index("uq_investigation_case_snapshot", table_name="investigation_runs")
