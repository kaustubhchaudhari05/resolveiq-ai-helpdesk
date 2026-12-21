"""Knowledge chunks with embeddings (pgvector) and index status on documents.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class _Vector(sa.types.UserDefinedType[Any]):
    """pgvector `vector` of any dimension (the extension exists since 0001)."""

    cache_ok = True

    def get_col_spec(self, **_: Any) -> str:
        return "vector"


DOCUMENT_CHECKS = {
    "ck_knowledge_documents_index_status_valid": (
        "index_status IN ('PENDING', 'RUNNING', 'READY', 'FAILED')"
    ),
    "ck_knowledge_documents_index_error_code_length": (
        "index_error_code IS NULL OR char_length(index_error_code) BETWEEN 1 AND 64"
    ),
    "ck_knowledge_documents_index_failed_has_code": (
        "(index_status = 'FAILED') = (index_error_code IS NOT NULL)"
    ),
    "ck_knowledge_documents_index_model_length": (
        "index_model IS NULL OR char_length(index_model) BETWEEN 1 AND 200"
    ),
    "ck_knowledge_documents_chunk_count_range": "chunk_count >= 0",
}


def upgrade() -> None:
    op.add_column(
        "knowledge_documents",
        sa.Column("index_status", sa.Text(), server_default="PENDING", nullable=False),
    )
    # Volatile default: every existing row gets its own job id.
    op.add_column(
        "knowledge_documents",
        sa.Column(
            "index_job_id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
    )
    op.add_column("knowledge_documents", sa.Column("index_error_code", sa.Text(), nullable=True))
    op.add_column("knowledge_documents", sa.Column("index_model", sa.Text(), nullable=True))
    op.add_column(
        "knowledge_documents",
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "knowledge_documents",
        sa.Column(
            "index_requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.add_column(
        "knowledge_documents",
        sa.Column("index_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "knowledge_documents", sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Documents uploaded before indexing existed were never queued: date their
    # request back so a re-index is accepted at once instead of after 15 minutes.
    op.execute("UPDATE knowledge_documents SET index_requested_at = created_at")
    for name, condition in DOCUMENT_CHECKS.items():
        op.create_check_constraint(op.f(name), "knowledge_documents", condition)
    op.create_index(
        "uq_knowledge_documents_index_job_id",
        "knowledge_documents",
        ["index_job_id"],
        unique=True,
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("embedding", _Vector(), nullable=False),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("chunk_index >= 0", name=op.f("ck_knowledge_chunks_chunk_index_range")),
        sa.CheckConstraint(
            "char_length(text) BETWEEN 1 AND 1150", name=op.f("ck_knowledge_chunks_text_length")
        ),
        sa.CheckConstraint(
            "char_start >= 0 AND char_end - char_start = char_length(text)",
            name=op.f("ck_knowledge_chunks_char_range_valid"),
        ),
        sa.CheckConstraint(
            "char_length(embedding_model) BETWEEN 1 AND 200",
            name=op.f("ck_knowledge_chunks_embedding_model_length"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["knowledge_documents.id", "knowledge_documents.organization_id"],
            name=op.f("fk_knowledge_chunks_document_id_knowledge_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_chunks")),
        sa.UniqueConstraint(
            "document_id", "chunk_index", name=op.f("uq_knowledge_chunks_document_id_chunk_index")
        ),
    )
    op.create_index(
        "ix_knowledge_chunks_organization_id_embedding_model",
        "knowledge_chunks",
        ["organization_id", "embedding_model"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_knowledge_chunks_organization_id_embedding_model", table_name="knowledge_chunks"
    )
    op.drop_table("knowledge_chunks")
    op.drop_index("uq_knowledge_documents_index_job_id", table_name="knowledge_documents")
    for name in DOCUMENT_CHECKS:
        op.drop_constraint(op.f(name), "knowledge_documents", type_="check")
    for column in (
        "indexed_at",
        "index_started_at",
        "index_requested_at",
        "chunk_count",
        "index_model",
        "index_error_code",
        "index_job_id",
        "index_status",
    ):
        op.drop_column("knowledge_documents", column)
