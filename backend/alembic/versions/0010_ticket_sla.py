"""Ticket SLA deadlines, and system events for missed deadlines.

Existing tickets get deadlines from their creation time and priority (targets
as in app/modules/tickets/sla.py at the time of writing). Their first response
is the earliest public comment by someone other than the requester; tickets
WAITING_FOR_EMPLOYEE are paused from their last update. Deadlines that have
already passed are marked as breached here, without notifications or audit
events, so the first scheduled check does not announce old tickets.

Audit events may now have no actor (the scheduled check).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDIT_ACTIONS = (
    "'ticket.created', 'ticket.updated', 'ticket.assignee_changed', "
    "'ticket.status_changed', 'ticket.ai_suggestion_applied', 'organization.created', "
    "'organization.renamed', 'membership.added', 'membership.role_changed', "
    "'membership.removed', 'knowledge_document.uploaded', 'knowledge_document.updated', "
    "'knowledge_document.deleted'"
)
NOTIFICATION_KINDS = "'ticket.assigned', 'ticket.status_changed', 'ticket.commented'"
SLA_BREACHED = "'ticket.sla_breached'"

# Hours: (first response, resolution).
TARGETS = {"CRITICAL": (1, 4), "HIGH": (4, 24), "MEDIUM": (8, 72), "LOW": (24, 120)}

COLUMNS = (
    "first_response_due_at",
    "resolution_due_at",
    "first_responded_at",
    "sla_paused_at",
    "response_breached_at",
    "resolution_breached_at",
)
INDEX = "ix_tickets_organization_id_resolution_due_at"


def _replace_check(table: str, name: str, condition: str) -> None:
    # op.f: the name is final, not run through the naming convention again.
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def _hours(index: int) -> str:
    cases = " ".join(
        f"WHEN '{priority}' THEN interval '{hours[index]} hours'"
        for priority, hours in TARGETS.items()
    )
    return f"CASE priority {cases} END"


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column("tickets", sa.Column(column, sa.DateTime(timezone=True), nullable=True))
    op.execute(
        f"""
        UPDATE tickets SET
            first_response_due_at = created_at + {_hours(0)},
            resolution_due_at = created_at + {_hours(1)},
            sla_paused_at = CASE WHEN status = 'WAITING_FOR_EMPLOYEE' THEN updated_at END,
            first_responded_at = (
                SELECT min(c.created_at) FROM ticket_comments c
                WHERE c.ticket_id = tickets.id
                  AND NOT c.is_internal
                  AND c.author_id <> tickets.requester_id
            )
        """,  # noqa: S608 - built from the constants above only
    )
    op.execute(
        """
        UPDATE tickets SET response_breached_at = now()
        WHERE first_responded_at IS NULL AND first_response_due_at <= now()
          AND status NOT IN ('RESOLVED', 'CLOSED', 'WAITING_FOR_EMPLOYEE')
        """
    )
    op.execute(
        """
        UPDATE tickets SET resolution_breached_at = now()
        WHERE resolution_due_at <= now()
          AND status NOT IN ('RESOLVED', 'CLOSED', 'WAITING_FOR_EMPLOYEE')
        """
    )
    op.alter_column("tickets", "first_response_due_at", nullable=False)
    op.alter_column("tickets", "resolution_due_at", nullable=False)
    op.create_index(INDEX, "tickets", ["organization_id", "resolution_due_at"])

    op.alter_column("audit_events", "actor_id", nullable=True)
    _replace_check(
        "audit_events",
        "ck_audit_events_action_valid",
        f"action IN ({AUDIT_ACTIONS}, {SLA_BREACHED})",
    )
    _replace_check(
        "notifications",
        "ck_notifications_kind_valid",
        f"kind IN ({NOTIFICATION_KINDS}, {SLA_BREACHED})",
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'ticket.sla_breached'")
    _replace_check(
        "notifications", "ck_notifications_kind_valid", f"kind IN ({NOTIFICATION_KINDS})"
    )
    # SLA events are the only ones without an actor (the trigger blocks only UPDATE).
    op.execute("DELETE FROM audit_events WHERE action = 'ticket.sla_breached' OR actor_id IS NULL")
    _replace_check("audit_events", "ck_audit_events_action_valid", f"action IN ({AUDIT_ACTIONS})")
    op.alter_column("audit_events", "actor_id", nullable=False)

    op.drop_index(INDEX, table_name="tickets")
    for column in reversed(COLUMNS):
        op.drop_column("tickets", column)
