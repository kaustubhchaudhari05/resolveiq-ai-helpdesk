"""Notification use cases: create them with a ticket change, list and mark them
read for the caller in one organization."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.permissions import Permission, role_has_permission
from app.modules.notifications.models import Notification
from app.modules.notifications.rules import Planned
from app.modules.organizations.models import Membership
from app.modules.tickets.models import Ticket

# Notifications older than this are deleted by the daily cleanup job.
RETENTION = timedelta(days=90)


@dataclass(frozen=True)
class Reader:
    """The caller, in one organization, and what their role lets them see."""

    organization_id: uuid.UUID
    user_id: uuid.UUID
    can_read_all: bool
    can_read_internal: bool


@dataclass(frozen=True)
class NotificationRow:
    notification: Notification
    ticket_number: int
    ticket_title: str


@dataclass(frozen=True)
class NotificationPage:
    items: list[NotificationRow]
    total: int
    unread_count: int


def _not_found() -> NotFoundError:
    return NotFoundError("Notification not found.", code="NOTIFICATION_NOT_FOUND")


async def notify(
    session: AsyncSession,
    ticket: Ticket,
    actor_id: uuid.UUID | None,
    planned: Sequence[Planned],
) -> list[Notification]:
    """Store `planned` notifications in the caller's transaction, for recipients
    who are still members and may see the ticket (and internal notes).
    `actor_id` None: the system (the scheduled SLA check)."""
    if not planned:
        return []
    rows = await session.execute(
        select(Membership.user_id, Membership.role).where(
            Membership.organization_id == ticket.organization_id,
            Membership.user_id.in_([p.user_id for p in planned]),
        )
    )
    roles = {user_id: role for user_id, role in rows}
    created: list[Notification] = []
    for item in planned:
        role = roles.get(item.user_id)
        if role is None:
            continue
        if item.user_id != ticket.requester_id and not role_has_permission(
            role, Permission.TICKET_READ_ALL
        ):
            continue
        if item.data.get("isInternal") is True and not role_has_permission(
            role, Permission.COMMENT_INTERNAL
        ):
            continue
        notification = Notification(
            organization_id=ticket.organization_id,
            ticket_id=ticket.id,
            user_id=item.user_id,
            actor_id=actor_id,
            kind=item.kind,
            data=dict(item.data),
        )
        session.add(notification)
        created.append(notification)
    if created:
        await session.flush()
    return created


def _visible(reader: Reader) -> ColumnElement[bool]:
    """The caller's own notifications in this organization, for tickets and
    notes they may still see (a role can change after a notification)."""
    return and_(
        Notification.organization_id == reader.organization_id,
        Notification.user_id == reader.user_id,
        true() if reader.can_read_all else Ticket.requester_id == reader.user_id,
        true()
        if reader.can_read_internal
        else or_(
            ~Notification.data.has_key("isInternal"),
            Notification.data["isInternal"].as_boolean().is_(False),
        ),
    )


async def list_notifications(
    session: AsyncSession, reader: Reader, *, unread_only: bool, offset: int, limit: int
) -> NotificationPage:
    """Newest first; `unread_count` counts all visible unread ones."""
    joined = select(Notification).join(
        Ticket,
        and_(Ticket.id == Notification.ticket_id, Ticket.organization_id == reader.organization_id),
    )
    visible = _visible(reader)
    unread = Notification.read_at.is_(None)
    filtered = joined.where(visible, unread) if unread_only else joined.where(visible)

    total = await session.scalar(select(func.count()).select_from(filtered.subquery()))
    unread_count = await session.scalar(
        select(func.count()).select_from(joined.where(visible, unread).subquery())
    )
    rows = await session.execute(
        filtered.add_columns(Ticket.number, Ticket.title)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = [NotificationRow(n, number, title) for n, number, title in rows]
    return NotificationPage(items, total or 0, unread_count or 0)


async def mark_read(session: AsyncSession, reader: Reader, notification_id: uuid.UUID) -> None:
    """404 unless it is the caller's notification in this organization."""
    notification = await session.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.organization_id == reader.organization_id,
            Notification.user_id == reader.user_id,
        )
    )
    if notification is None:
        raise _not_found()
    if notification.read_at is None:
        notification.read_at = datetime.now(UTC)
        await session.flush()


async def mark_all_read(session: AsyncSession, reader: Reader) -> int:
    result = await session.execute(
        update(Notification)
        .where(
            Notification.organization_id == reader.organization_id,
            Notification.user_id == reader.user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def delete_expired(session: AsyncSession, *, now: datetime) -> int:
    """Delete notifications older than RETENTION (all organizations: a job)."""
    result = await session.execute(
        delete(Notification)
        .where(Notification.created_at < now - RETENTION)
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)
