"""Ticket and comment queries. Every query is constrained by organization_id."""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tickets.enums import TicketCategory, TicketPriority, TicketStatus
from app.modules.tickets.models import Ticket, TicketComment
from app.modules.users.models import User


class TicketSort(StrEnum):
    CREATED_AT = "createdAt"
    CREATED_AT_DESC = "-createdAt"
    UPDATED_AT = "updatedAt"
    UPDATED_AT_DESC = "-updatedAt"
    PRIORITY = "priority"
    PRIORITY_DESC = "-priority"
    NUMBER = "number"
    NUMBER_DESC = "-number"


@dataclass(frozen=True)
class TicketFilters:
    statuses: Sequence[TicketStatus] = ()
    priorities: Sequence[TicketPriority] = ()
    categories: Sequence[TicketCategory] = ()
    # Only tickets this user requested (employees always get this).
    requester_id: uuid.UUID | None = None
    # `assignee_id` wins over `unassigned`.
    assignee_id: uuid.UUID | None = None
    unassigned: bool = False


@dataclass(frozen=True)
class UserSummary:
    id: uuid.UUID
    username: str | None
    email: str | None


@dataclass
class UserDirectory:
    """Users referenced by tickets or comments, looked up in one query."""

    users: dict[uuid.UUID, UserSummary] = field(default_factory=dict)

    def get(self, user_id: uuid.UUID | None) -> UserSummary | None:
        return None if user_id is None else self.users.get(user_id)

    def require(self, user_id: uuid.UUID) -> UserSummary:
        return self.users[user_id]


_PRIORITY_RANK = case(
    {priority.value: rank for rank, priority in enumerate(TicketPriority)},
    value=Ticket.priority,
)

_SORT_COLUMNS: dict[TicketSort, ColumnElement[Any]] = {
    TicketSort.CREATED_AT: Ticket.created_at.asc(),
    TicketSort.CREATED_AT_DESC: Ticket.created_at.desc(),
    TicketSort.UPDATED_AT: Ticket.updated_at.asc(),
    TicketSort.UPDATED_AT_DESC: Ticket.updated_at.desc(),
    TicketSort.PRIORITY: _PRIORITY_RANK.asc(),
    TicketSort.PRIORITY_DESC: _PRIORITY_RANK.desc(),
    TicketSort.NUMBER: Ticket.number.asc(),
    TicketSort.NUMBER_DESC: Ticket.number.desc(),
}


class TicketRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def next_number(self, organization_id: uuid.UUID) -> int:
        """The next per-organization number. Call only while holding the organization
        row lock, so two tickets cannot get the same number."""
        highest = await self._session.scalar(
            select(func.max(Ticket.number)).where(Ticket.organization_id == organization_id)
        )
        return int(highest or 0) + 1

    async def get_by_number(
        self, organization_id: uuid.UUID, number: int, *, for_update: bool = False
    ) -> Ticket | None:
        query = select(Ticket).where(
            Ticket.organization_id == organization_id, Ticket.number == number
        )
        if for_update:
            query = query.with_for_update()
        return await self._session.scalar(query)

    async def page(
        self,
        organization_id: uuid.UUID,
        filters: TicketFilters,
        *,
        sort: TicketSort,
        offset: int,
        limit: int,
    ) -> tuple[list[Ticket], int]:
        conditions: list[ColumnElement[bool]] = [Ticket.organization_id == organization_id]
        if filters.statuses:
            conditions.append(Ticket.status.in_(filters.statuses))
        if filters.priorities:
            conditions.append(Ticket.priority.in_(filters.priorities))
        if filters.categories:
            conditions.append(Ticket.category.in_(filters.categories))
        if filters.requester_id is not None:
            conditions.append(Ticket.requester_id == filters.requester_id)
        if filters.assignee_id is not None:
            conditions.append(Ticket.assignee_id == filters.assignee_id)
        elif filters.unassigned:
            conditions.append(Ticket.assignee_id.is_(None))

        total = int(
            await self._session.scalar(select(func.count()).select_from(Ticket).where(*conditions))
            or 0
        )
        tickets = await self._session.scalars(
            select(Ticket)
            .where(*conditions)
            .order_by(_SORT_COLUMNS[sort], Ticket.number.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(tickets), total

    async def users(self, user_ids: Iterable[uuid.UUID | None]) -> UserDirectory:
        ids = {user_id for user_id in user_ids if user_id is not None}
        if not ids:
            return UserDirectory()
        rows = await self._session.execute(
            select(User.id, User.username, User.email).where(User.id.in_(ids))
        )
        return UserDirectory(
            {
                user_id: UserSummary(id=user_id, username=username, email=email)
                for user_id, username, email in rows
            }
        )


class CommentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(
        self,
        organization_id: uuid.UUID,
        ticket_id: uuid.UUID,
        *,
        include_internal: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[TicketComment], int]:
        """Comments oldest first; internal ones only when `include_internal`."""
        conditions: list[ColumnElement[bool]] = [
            TicketComment.organization_id == organization_id,
            TicketComment.ticket_id == ticket_id,
        ]
        if not include_internal:
            conditions.append(TicketComment.is_internal.is_(False))
        total = int(
            await self._session.scalar(
                select(func.count()).select_from(TicketComment).where(*conditions)
            )
            or 0
        )
        comments = await self._session.scalars(
            select(TicketComment)
            .where(*conditions)
            .order_by(TicketComment.created_at, TicketComment.id)
            .offset(offset)
            .limit(limit)
        )
        return list(comments), total
