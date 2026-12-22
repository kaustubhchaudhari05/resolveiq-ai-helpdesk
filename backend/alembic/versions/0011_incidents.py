"""Incidents, the ticket link and their audit actions.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIONS = (
    "'ticket.created', 'ticket.updated', 'ticket.assignee_changed', "
    "'ticket.status_changed', 'ticket.ai_suggestion_applied', 'ticket.sla_breached', "
    "'organization.created', 'organization.renamed', 'membership.added', "
    "'membership.role_changed', 'membership.removed', 'knowledge_document.uploaded', "
    "'knowledge_document.updated', 'knowledge_document.deleted'"
)
NEW_ACTIONS = (
    "'ticket.incident_changed', 'incident.created', 'incident.updated', 'incident.status_changed'"
)
TARGET_TYPES = "'ticket', 'membership', 'organization', 'knowledge_document'"


def _replace_check(name: str, condition: str) -> None:
    # op.f: the name is final, not run through the naming convention again.
    op.drop_constraint(op.f(name), "audit_events", type_="check")
    op.create_check_constraint(op.f(name), "audit_events", condition)


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("affected_service", sa.Text(), nullable=True),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'INVESTIGATING'"), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("number > 0", name=op.f("ck_incidents_number_positive")),
        sa.CheckConstraint(
            "char_length(btrim(title)) BETWEEN 1 AND 200", name=op.f("ck_incidents_title_length")
        ),
        sa.CheckConstraint(
            "char_length(btrim(description)) BETWEEN 1 AND 10000",
            name=op.f("ck_incidents_description_length"),
        ),
        sa.CheckConstraint(
            "affected_service IS NULL OR char_length(btrim(affected_service)) BETWEEN 1 AND 200",
            name=op.f("ck_incidents_affected_service_length"),
        ),
        sa.CheckConstraint(
            "severity IN ('SEV1', 'SEV2', 'SEV3', 'SEV4')", name=op.f("ck_incidents_severity_valid")
        ),
        sa.CheckConstraint(
            "status IN ('INVESTIGATING', 'IDENTIFIED', 'MONITORING', 'RESOLVED')",
            name=op.f("ck_incidents_status_valid"),
        ),
        sa.CheckConstraint(
            "(status = 'RESOLVED') = (resolved_at IS NOT NULL)",
            name=op.f("ck_incidents_resolved_at_matches"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_incidents_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_incidents_owner_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_incidents_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incidents")),
        sa.UniqueConstraint("id", "organization_id", name=op.f("uq_incidents_id_organization_id")),
        sa.UniqueConstraint(
            "organization_id", "number", name=op.f("uq_incidents_organization_id_number")
        ),
    )
    op.create_index(
        "ix_incidents_organization_id_status", "incidents", ["organization_id", "status"]
    )

    op.add_column("tickets", sa.Column("incident_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_tickets_incident_id_incidents",
        "tickets",
        "incidents",
        ["incident_id", "organization_id"],
        ["id", "organization_id"],
    )
    op.create_index(
        "ix_tickets_organization_id_incident_id", "tickets", ["organization_id", "incident_id"]
    )

    _replace_check("ck_audit_events_action_valid", f"action IN ({ACTIONS}, {NEW_ACTIONS})")
    _replace_check(
        "ck_audit_events_target_type_valid", f"target_type IN ({TARGET_TYPES}, 'incident')"
    )


def downgrade() -> None:
    # Incident events go with the incidents (the trigger blocks only UPDATE).
    op.execute(
        "DELETE FROM audit_events WHERE target_type = 'incident' "
        "OR action = 'ticket.incident_changed'"
    )
    _replace_check("ck_audit_events_target_type_valid", f"target_type IN ({TARGET_TYPES})")
    _replace_check("ck_audit_events_action_valid", f"action IN ({ACTIONS})")

    op.drop_index("ix_tickets_organization_id_incident_id", table_name="tickets")
    op.drop_constraint("fk_tickets_incident_id_incidents", "tickets", type_="foreignkey")
    op.drop_column("tickets", "incident_id")
    op.drop_index("ix_incidents_organization_id_status", table_name="incidents")
    op.drop_table("incidents")
