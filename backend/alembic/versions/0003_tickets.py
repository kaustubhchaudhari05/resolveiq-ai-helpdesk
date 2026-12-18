"""Tickets and ticket comments.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column[uuid.UUID]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _timestamp(name: str) -> sa.Column[datetime]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "tickets",
        _id(),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("assignee_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("affected_service", sa.Text(), nullable=True),
        sa.Column("priority", sa.Text(), server_default=sa.text("'MEDIUM'"), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'OPEN'"), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("number > 0", name=op.f("ck_tickets_number_positive")),
        sa.CheckConstraint(
            "char_length(btrim(title)) BETWEEN 1 AND 200", name=op.f("ck_tickets_title_length")
        ),
        sa.CheckConstraint(
            "char_length(btrim(description)) BETWEEN 1 AND 10000",
            name=op.f("ck_tickets_description_length"),
        ),
        sa.CheckConstraint(
            "affected_service IS NULL OR char_length(btrim(affected_service)) BETWEEN 1 AND 200",
            name=op.f("ck_tickets_affected_service_length"),
        ),
        sa.CheckConstraint(
            "category IS NULL OR category IN "
            "('HARDWARE', 'SOFTWARE', 'NETWORK', 'ACCESS', 'EMAIL', 'OTHER')",
            name=op.f("ck_tickets_category_valid"),
        ),
        sa.CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name=op.f("ck_tickets_priority_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'IN_PROGRESS', 'WAITING_FOR_EMPLOYEE', 'RESOLVED', 'CLOSED')",
            name=op.f("ck_tickets_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_tickets_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requester_id"],
            ["users.id"],
            name=op.f("fk_tickets_requester_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assignee_id"],
            ["users.id"],
            name=op.f("fk_tickets_assignee_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tickets")),
        sa.UniqueConstraint(
            "organization_id", "number", name=op.f("uq_tickets_organization_id_number")
        ),
        sa.UniqueConstraint("id", "organization_id", name=op.f("uq_tickets_id_organization_id")),
    )
    op.create_index("ix_tickets_organization_id_status", "tickets", ["organization_id", "status"])
    op.create_index(
        "ix_tickets_organization_id_assignee_id", "tickets", ["organization_id", "assignee_id"]
    )
    op.create_index(
        "ix_tickets_organization_id_requester_id", "tickets", ["organization_id", "requester_id"]
    )

    op.create_table(
        "ticket_comments",
        _id(),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("ticket_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_internal", sa.Boolean(), server_default=sa.false(), nullable=False),
        _timestamp("created_at"),
        sa.CheckConstraint(
            "char_length(btrim(body)) BETWEEN 1 AND 10000",
            name=op.f("ck_ticket_comments_body_length"),
        ),
        sa.ForeignKeyConstraint(
            ["ticket_id", "organization_id"],
            ["tickets.id", "tickets.organization_id"],
            name=op.f("fk_ticket_comments_ticket_id_tickets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name=op.f("fk_ticket_comments_author_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ticket_comments")),
    )
    op.create_index(
        "ix_ticket_comments_ticket_id_created_at", "ticket_comments", ["ticket_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_ticket_comments_ticket_id_created_at", table_name="ticket_comments")
    op.drop_table("ticket_comments")
    op.drop_index("ix_tickets_organization_id_requester_id", table_name="tickets")
    op.drop_index("ix_tickets_organization_id_assignee_id", table_name="tickets")
    op.drop_index("ix_tickets_organization_id_status", table_name="tickets")
    op.drop_table("tickets")
