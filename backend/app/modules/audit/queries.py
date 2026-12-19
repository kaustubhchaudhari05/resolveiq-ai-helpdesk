"""Reading the audit log: the organization's full log (admins) and the history of
one ticket (anyone who can see the ticket)."""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditAction, AuditEvent, AuditTargetType
from app.modules.audit.repository import AuditRepository
from app.modules.users.repository import UserDirectory, UserRepository

TICKET_HISTORY_ACTIONS = (
    AuditAction.TICKET_CREATED,
    AuditAction.TICKET_UPDATED,
    AuditAction.TICKET_ASSIGNEE_CHANGED,
    AuditAction.TICKET_STATUS_CHANGED,
    AuditAction.TICKET_AI_SUGGESTION_APPLIED,
)


@dataclass(frozen=True)
class EventPage:
    events: list[AuditEvent]
    total: int
    users: UserDirectory


async def organization_log(
    session: AsyncSession,
    organization_id: uuid.UUID,
    *,
    target_type: AuditTargetType | None,
    target_id: uuid.UUID | None,
    offset: int,
    limit: int,
) -> EventPage:
    """Newest first."""
    events, total = await AuditRepository(session).page(
        organization_id, target_type=target_type, target_id=target_id, offset=offset, limit=limit
    )
    return EventPage(events, total, await _users(session, events))


async def ticket_history(
    session: AsyncSession,
    organization_id: uuid.UUID,
    ticket_id: uuid.UUID,
    *,
    offset: int,
    limit: int,
) -> EventPage:
    """Oldest first. The caller has already checked that the ticket is visible."""
    events, total = await AuditRepository(session).page(
        organization_id,
        target_type=AuditTargetType.TICKET,
        target_id=ticket_id,
        actions=TICKET_HISTORY_ACTIONS,
        newest_first=False,
        offset=offset,
        limit=limit,
    )
    return EventPage(events, total, await _users(session, events))


async def _users(session: AsyncSession, events: list[AuditEvent]) -> UserDirectory:
    return await UserRepository(session).directory(event.actor_id for event in events)
