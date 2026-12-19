"""AI analyses of tickets (suggestions, kept separate from ticket fields).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _text_length(column: str, maximum: int) -> str:
    return f"{column} IS NULL OR char_length(btrim({column})) BETWEEN 1 AND {maximum}"


def upgrade() -> None:
    op.create_table(
        "ticket_ai_analyses",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("ticket_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("requested_by_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("affected_service", sa.Text(), nullable=True),
        sa.Column("priority", sa.Text(), nullable=True),
        sa.Column("priority_reason", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("ticket_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'FAILED')",
            name=op.f("ck_ticket_ai_analyses_status_valid"),
        ),
        sa.CheckConstraint(
            "category IS NULL OR category IN "
            "('HARDWARE', 'SOFTWARE', 'NETWORK', 'ACCESS', 'EMAIL', 'OTHER')",
            name=op.f("ck_ticket_ai_analyses_category_valid"),
        ),
        sa.CheckConstraint(
            "priority IS NULL OR priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name=op.f("ck_ticket_ai_analyses_priority_valid"),
        ),
        sa.CheckConstraint(
            _text_length("affected_service", 200),
            name=op.f("ck_ticket_ai_analyses_affected_service_length"),
        ),
        sa.CheckConstraint(
            _text_length("priority_reason", 500),
            name=op.f("ck_ticket_ai_analyses_priority_reason_length"),
        ),
        sa.CheckConstraint(
            _text_length("summary", 1000), name=op.f("ck_ticket_ai_analyses_summary_length")
        ),
        sa.CheckConstraint(
            _text_length("error_code", 64), name=op.f("ck_ticket_ai_analyses_error_code_length")
        ),
        sa.CheckConstraint(
            "status <> 'SUCCEEDED' OR (category IS NOT NULL AND priority IS NOT NULL "
            "AND priority_reason IS NOT NULL AND summary IS NOT NULL)",
            name=op.f("ck_ticket_ai_analyses_succeeded_has_result"),
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR error_code IS NOT NULL",
            name=op.f("ck_ticket_ai_analyses_failed_has_code"),
        ),
        sa.ForeignKeyConstraint(
            ["ticket_id", "organization_id"],
            ["tickets.id", "tickets.organization_id"],
            name=op.f("fk_ticket_ai_analyses_ticket_id_tickets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["users.id"],
            name=op.f("fk_ticket_ai_analyses_requested_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ticket_ai_analyses")),
    )
    op.create_index(
        "ix_ticket_ai_analyses_ticket_id_created_at",
        "ticket_ai_analyses",
        ["ticket_id", "created_at"],
    )
    op.create_index(
        "uq_ticket_ai_analyses_active_ticket",
        "ticket_ai_analyses",
        ["ticket_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING', 'RUNNING')"),
    )


def downgrade() -> None:
    op.drop_index("uq_ticket_ai_analyses_active_ticket", table_name="ticket_ai_analyses")
    op.drop_index("ix_ticket_ai_analyses_ticket_id_created_at", table_name="ticket_ai_analyses")
    op.drop_table("ticket_ai_analyses")
