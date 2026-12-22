"""The scheduled SLA check: mark tickets whose deadline passed, notify and audit.

Each mark is set by one UPDATE ... WHERE <mark> IS NULL, so a ticket is marked,
notified and audited once per deadline even when checks overlap or retry.
Tickets that are resolved, closed or waiting (resolution clock paused) are not
checked; a missed first response is not marked once the ticket was answered.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.permissions import OrgRole, Permission, role_has_permission
from app.modules.audit.models import AuditAction, AuditTargetType
from app.modules.audit.service import SYSTEM, record
from app.modules.notifications import service as notifications
from app.modules.notifications.models import Notification, NotificationKind
from app.modules.notifications.rules import Planned
from app.modules.organizations.models import Membership
from app.modules.tickets.models import Ticket
from app.modules.tickets.sla import DONE_STATUSES

# Tickets marked per deadline kind and run; the rest wait for the next run.
BATCH_SIZE = 500


class Deadline(StrEnum):
    RESPONSE = "response"
    RESOLUTION = "resolution"


@dataclass(frozen=True)
class Breach:
    ticket: Ticket
    deadline: Deadline
    notifications: tuple[Notification, ...]


Mark = InstrumentedAttribute[datetime | None]


def _due(deadline: Deadline, now: datetime) -> tuple[Mark, list[ColumnElement[bool]]]:
    if deadline is Deadline.RESPONSE:
        return Ticket.response_breached_at, [
            Ticket.response_breached_at.is_(None),
            Ticket.first_responded_at.is_(None),
            Ticket.first_response_due_at <= now,
        ]
    return Ticket.resolution_breached_at, [
        Ticket.resolution_breached_at.is_(None),
        Ticket.resolution_due_at <= now,
    ]


async def _mark(session: AsyncSession, deadline: Deadline, now: datetime) -> list[Ticket]:
    mark, conditions = _due(deadline, now)
    due = (
        select(Ticket.id)
        .where(
            *conditions,
            Ticket.status.not_in(DONE_STATUSES),
            Ticket.sla_paused_at.is_(None),
        )
        .order_by(Ticket.id)
        .limit(BATCH_SIZE)
        .with_for_update(skip_locked=True)
    )
    result = await session.scalars(
        update(Ticket)
        .where(Ticket.id.in_(due.scalar_subquery()), *conditions)
        # updated_at stays: nobody edited the ticket.
        .values({mark: now, Ticket.updated_at: Ticket.updated_at})
        .returning(Ticket)
        .execution_options(synchronize_session=False)
    )
    return list(result)


async def _recipients(session: AsyncSession, ticket: Ticket) -> list[uuid.UUID]:
    """The assignee while they are staff here, otherwise the organization's admins."""
    rows = await session.execute(
        select(Membership.user_id, Membership.role).where(
            Membership.organization_id == ticket.organization_id
        )
    )
    roles = {user_id: role for user_id, role in rows}
    assignee_role = None if ticket.assignee_id is None else roles.get(ticket.assignee_id)
    if ticket.assignee_id is not None and assignee_role is not None:
        if role_has_permission(assignee_role, Permission.TICKET_READ_ALL):
            return [ticket.assignee_id]
    return sorted(user_id for user_id, role in roles.items() if role is OrgRole.ORG_ADMIN)


async def check_breaches(session: AsyncSession, *, now: datetime) -> list[Breach]:
    """Mark, notify and audit in the caller's transaction (events go out after
    it commits)."""
    breaches: list[Breach] = []
    for deadline in Deadline:
        for ticket in await _mark(session, deadline, now):
            due_at = (
                ticket.first_response_due_at
                if deadline is Deadline.RESPONSE
                else ticket.resolution_due_at
            )
            record(
                session,
                SYSTEM,
                organization_id=ticket.organization_id,
                action=AuditAction.TICKET_SLA_BREACHED,
                target_type=AuditTargetType.TICKET,
                target_id=ticket.id,
                changes={"deadline": deadline.value, "dueAt": due_at.isoformat()},
            )
            planned: Sequence[Planned] = [
                Planned(user_id, NotificationKind.TICKET_SLA_BREACHED, {"deadline": deadline.value})
                for user_id in await _recipients(session, ticket)
            ]
            created = await notifications.notify(session, ticket, None, planned)
            breaches.append(Breach(ticket, deadline, tuple(created)))
    await session.flush()
    return breaches
