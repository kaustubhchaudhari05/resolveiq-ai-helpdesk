"""Audit action ticket.ai_suggestion_applied.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "ck_audit_events_action_valid"
ACTIONS = (
    "'ticket.created', 'ticket.updated', 'ticket.assignee_changed', "
    "'ticket.status_changed', 'organization.created', 'organization.renamed', "
    "'membership.added', 'membership.role_changed', 'membership.removed'"
)
NEW_ACTION = "'ticket.ai_suggestion_applied'"


def _replace_check(actions: str) -> None:
    # op.f: the name is final, not run through the naming convention again.
    op.drop_constraint(op.f(CONSTRAINT), "audit_events", type_="check")
    op.create_check_constraint(op.f(CONSTRAINT), "audit_events", f"action IN ({actions})")


def upgrade() -> None:
    _replace_check(f"{ACTIONS}, {NEW_ACTION}")


def downgrade() -> None:
    # Keep the events: they become ticket.updated (their changes still carry the
    # analysisId). The no-update trigger is off only inside this transaction.
    op.execute("ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_update")
    op.execute(
        "UPDATE audit_events SET action = 'ticket.updated' "
        "WHERE action = 'ticket.ai_suggestion_applied'"
    )
    op.execute("ALTER TABLE audit_events ENABLE TRIGGER audit_events_no_update")
    _replace_check(ACTIONS)
