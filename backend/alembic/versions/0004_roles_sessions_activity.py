"""Add explicitly granted workspaces, per-login active role and lifecycle events."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "user_role_grants",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role_name", sa.String(32), primary_key=True),
        sa.Column("granted_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "role_name IN ('ADMIN','TRADE_OPERATIONS','RECONCILIATION_SPECIALIST',"
            "'EXCEPTION_INVESTIGATOR','SUPERVISOR','AUDITOR')", name="ck_workspace_role_name"),
    )
    op.create_index("ix_user_role_grants_user_id", "user_role_grants", ["user_id"])
    op.execute(sa.text("""
        INSERT INTO user_role_grants (user_id, role_name, granted_by, granted_at)
        SELECT id,
          CASE role WHEN 'ADMIN' THEN 'ADMIN' WHEN 'OPERATIONS' THEN 'TRADE_OPERATIONS'
                    WHEN 'APPROVER' THEN 'SUPERVISOR' ELSE 'AUDITOR' END,
          NULL, created_at
        FROM users
    """))
    op.create_table(
        "auth_sessions",
        sa.Column("family_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("active_role", sa.String(32), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.execute(sa.text("""
        INSERT INTO auth_sessions (family_id, user_id, active_role, updated_at)
        SELECT DISTINCT ON (rt.family_id) rt.family_id, rt.user_id,
          CASE u.role WHEN 'ADMIN' THEN 'ADMIN' WHEN 'OPERATIONS' THEN 'TRADE_OPERATIONS'
                      WHEN 'APPROVER' THEN 'SUPERVISOR' ELSE 'AUDITOR' END,
          CURRENT_TIMESTAMP
        FROM refresh_tokens rt JOIN users u ON u.id = rt.user_id
        WHERE NOT rt.revoked ORDER BY rt.family_id, rt.expires_at DESC
    """))
    op.create_table(
        "workflow_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("workflow_cases.id"), nullable=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id"), nullable=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("reconciliation_batches.id"), nullable=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("related_type", sa.String(32), nullable=True),
        sa.Column("related_id", sa.String(64), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=True),
        sa.Column("dedup_key", sa.String(180), nullable=False, unique=True),
        sa.Column("details", json_type, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("case_id", "document_id", "batch_id", "actor_id", "stage", "event_type",
                "status", "at"):
        op.create_index(f"ix_workflow_events_{col}", "workflow_events", [col])


def downgrade() -> None:
    for col in ("case_id", "document_id", "batch_id", "actor_id", "stage", "event_type",
                "status", "at"):
        op.drop_index(f"ix_workflow_events_{col}", table_name="workflow_events")
    op.drop_table("workflow_events")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_index("ix_user_role_grants_user_id", table_name="user_role_grants")
    op.drop_table("user_role_grants")
