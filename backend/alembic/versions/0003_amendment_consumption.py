"""Prevent already approved amendment evidence from being reused."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("case_amendments", sa.Column("status", sa.String(length=12),
                                                nullable=False, server_default="LINKED"))


def downgrade() -> None:
    op.drop_column("case_amendments", "status")
