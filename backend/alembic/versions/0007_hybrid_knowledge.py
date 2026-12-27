"""Add governed knowledge versions, provenance-rich chunks and portable vectors."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("knowledge_documents", sa.Column("family_id", sa.String(36), nullable=True))
    op.add_column("knowledge_documents", sa.Column("document_code", sa.String(80), nullable=False, server_default=""))
    op.add_column("knowledge_documents", sa.Column("conflict_group", sa.String(80), nullable=False, server_default=""))
    op.add_column("knowledge_documents", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("knowledge_documents", sa.Column("description", sa.Text(), nullable=False, server_default=""))
    op.add_column("knowledge_documents", sa.Column("issuer", sa.String(200), nullable=False, server_default="Fictional demonstration source"))
    op.add_column("knowledge_documents", sa.Column("source_reference", sa.String(500), nullable=False, server_default=""))
    op.add_column("knowledge_documents", sa.Column("effective_from", sa.Date()))
    op.add_column("knowledge_documents", sa.Column("effective_to", sa.Date()))
    op.add_column("knowledge_documents", sa.Column("sha256", sa.String(64), nullable=False, server_default=""))
    op.add_column("knowledge_documents", sa.Column("storage_key", sa.String(500), nullable=False, server_default=""))
    op.add_column("knowledge_documents", sa.Column("status", sa.String(32), nullable=False, server_default="READY_FOR_REVIEW"))
    op.add_column("knowledge_documents", sa.Column("review_status", sa.String(24), nullable=False, server_default="PENDING"))
    op.add_column("knowledge_documents", sa.Column("approval_status", sa.String(24), nullable=False, server_default="PENDING"))
    op.add_column("knowledge_documents", sa.Column("uploaded_at", sa.DateTime(timezone=True)))
    op.add_column("knowledge_documents", sa.Column("approved_by", sa.String(36), sa.ForeignKey("users.id")))
    op.add_column("knowledge_documents", sa.Column("approved_at", sa.DateTime(timezone=True)))
    op.add_column("knowledge_documents", sa.Column("indexed_at", sa.DateTime(timezone=True)))
    op.add_column("knowledge_documents", sa.Column("indexing_mode", sa.String(24), nullable=False, server_default="KEYWORD_FALLBACK"))
    op.add_column("knowledge_documents", sa.Column("processing_error", sa.Text()))
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE knowledge_documents SET family_id = id, uploaded_at = created_at WHERE family_id IS NULL"))
    op.alter_column("knowledge_documents", "family_id", nullable=False)
    op.create_index("ix_knowledge_documents_family_id", "knowledge_documents", ["family_id"])
    op.create_index("ix_knowledge_documents_status", "knowledge_documents", ["status"])
    op.create_index("ix_knowledge_documents_sha256", "knowledge_documents", ["sha256"])
    op.create_index("uq_knowledge_file_sha256", "knowledge_documents", ["sha256"], unique=True,
                    postgresql_where=sa.text("sha256 <> ''"), sqlite_where=sa.text("sha256 <> ''"))
    op.create_foreign_key("fk_knowledge_approved_by", "knowledge_documents", "users", ["approved_by"], ["id"])

    op.add_column("document_chunks", sa.Column("position", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("document_chunks", sa.Column("source_location", sa.String(200), nullable=False, server_default=""))
    op.add_column("document_chunks", sa.Column("heading", sa.String(300), nullable=False, server_default=""))
    op.add_column("document_chunks", sa.Column("content_hash", sa.String(64), nullable=False, server_default=""))
    op.add_column("document_chunks", sa.Column("metadata_json", json_type, nullable=False, server_default="{}"))
    op.create_index("ix_document_chunks_content_hash", "document_chunks", ["content_hash"])
    op.create_index("ix_document_chunks_text_fts", "document_chunks",
                    [sa.text("to_tsvector('english', text)")], postgresql_using="gin")
    op.create_table(
        "knowledge_embeddings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("chunk_id", sa.String(36), sa.ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("knowledge_document_id", sa.String(36), sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_version", sa.Integer(), nullable=False),
        sa.Column("model_id", sa.String(200), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column("vector", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("chunk_id", "model_id", name="uq_knowledge_embedding_model"),
    )
    op.create_index("ix_knowledge_embeddings_chunk_id", "knowledge_embeddings", ["chunk_id"])
    op.create_index("ix_knowledge_embeddings_knowledge_document_id", "knowledge_embeddings", ["knowledge_document_id"])

    roles = sa.table("roles", sa.column("name", sa.String()), sa.column("permissions", json_type))
    for name in ("ADMIN", "APPROVER"):
        permissions = bind.execute(sa.select(roles.c.permissions).where(roles.c.name == name)).scalar()
        if permissions is not None and "knowledge:approve" not in permissions:
            bind.execute(sa.update(roles).where(roles.c.name == name).values(
                permissions=list(permissions) + ["knowledge:approve"]))


def downgrade() -> None:
    op.drop_table("knowledge_embeddings")
    op.drop_index("ix_document_chunks_text_fts", table_name="document_chunks")
    op.drop_index("ix_document_chunks_content_hash", table_name="document_chunks")
    for name in ("metadata_json", "content_hash", "heading", "source_location", "position"):
        op.drop_column("document_chunks", name)
    op.drop_constraint("fk_knowledge_approved_by", "knowledge_documents", type_="foreignkey")
    for name in ("uq_knowledge_file_sha256", "ix_knowledge_documents_sha256", "ix_knowledge_documents_status", "ix_knowledge_documents_family_id"):
        op.drop_index(name, table_name="knowledge_documents")
    for name in ("processing_error", "indexing_mode", "indexed_at", "approved_at", "approved_by",
                 "uploaded_at", "approval_status", "review_status", "status", "storage_key", "sha256",
                 "effective_to", "effective_from", "source_reference", "issuer", "description", "version",
                 "conflict_group", "document_code", "family_id"):
        op.drop_column("knowledge_documents", name)
