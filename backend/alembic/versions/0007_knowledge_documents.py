"""Knowledge documents (extracted text) and their audit actions.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTION_CHECK = "ck_audit_events_action_valid"
TARGET_CHECK = "ck_audit_events_target_type_valid"
ACTIONS = (
    "'ticket.created', 'ticket.updated', 'ticket.assignee_changed', "
    "'ticket.status_changed', 'ticket.ai_suggestion_applied', 'organization.created', "
    "'organization.renamed', 'membership.added', 'membership.role_changed', "
    "'membership.removed'"
)
NEW_ACTIONS = (
    "'knowledge_document.uploaded', 'knowledge_document.updated', 'knowledge_document.deleted'"
)
TARGET_TYPES = "'ticket', 'membership', 'organization'"
NEW_TARGET_TYPE = "'knowledge_document'"


def _replace_check(name: str, condition: str) -> None:
    # op.f: the name is final, not run through the naming convention again.
    op.drop_constraint(op.f(name), "audit_events", type_="check")
    op.create_check_constraint(op.f(name), "audit_events", condition)


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("uploaded_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "char_length(btrim(title)) BETWEEN 1 AND 200",
            name=op.f("ck_knowledge_documents_title_length"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(filename)) BETWEEN 1 AND 255",
            name=op.f("ck_knowledge_documents_filename_length"),
        ),
        sa.CheckConstraint(
            "content_type IN ('text/plain', 'text/markdown', 'application/pdf')",
            name=op.f("ck_knowledge_documents_content_type_valid"),
        ),
        sa.CheckConstraint(
            "visibility IN ('STAFF', 'EVERYONE')",
            name=op.f("ck_knowledge_documents_visibility_valid"),
        ),
        sa.CheckConstraint(
            "size_bytes BETWEEN 1 AND 10485760",
            name=op.f("ck_knowledge_documents_size_bytes_range"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_knowledge_documents_sha256_format")
        ),
        sa.CheckConstraint(
            "char_count = char_length(text) AND char_count BETWEEN 1 AND 1000000",
            name=op.f("ck_knowledge_documents_text_length"),
        ),
        sa.CheckConstraint(
            "(page_count IS NOT NULL) = (content_type = 'application/pdf') "
            "AND (page_count IS NULL OR page_count BETWEEN 1 AND 500)",
            name=op.f("ck_knowledge_documents_page_count_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_knowledge_documents_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_id"],
            ["users.id"],
            name=op.f("fk_knowledge_documents_uploaded_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_documents")),
        sa.UniqueConstraint(
            "id", "organization_id", name=op.f("uq_knowledge_documents_id_organization_id")
        ),
        sa.UniqueConstraint(
            "organization_id", "sha256", name=op.f("uq_knowledge_documents_organization_id_sha256")
        ),
    )
    op.create_index(
        "ix_knowledge_documents_organization_id_created_at",
        "knowledge_documents",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "ix_knowledge_documents_organization_id_visibility",
        "knowledge_documents",
        ["organization_id", "visibility"],
    )
    _replace_check(ACTION_CHECK, f"action IN ({ACTIONS}, {NEW_ACTIONS})")
    _replace_check(TARGET_CHECK, f"target_type IN ({TARGET_TYPES}, {NEW_TARGET_TYPE})")


def downgrade() -> None:
    # The documents go away, and the old checks cannot hold their events, so the
    # knowledge audit events are deleted too (the trigger blocks only UPDATE).
    op.execute("DELETE FROM audit_events WHERE target_type = 'knowledge_document'")
    _replace_check(TARGET_CHECK, f"target_type IN ({TARGET_TYPES})")
    _replace_check(ACTION_CHECK, f"action IN ({ACTIONS})")
    op.drop_index(
        "ix_knowledge_documents_organization_id_visibility", table_name="knowledge_documents"
    )
    op.drop_index(
        "ix_knowledge_documents_organization_id_created_at", table_name="knowledge_documents"
    )
    op.drop_table("knowledge_documents")
