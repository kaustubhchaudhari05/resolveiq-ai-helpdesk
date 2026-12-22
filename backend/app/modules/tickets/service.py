"""Ticket use cases. Routes resolve the caller into a `Viewer`; these functions
enforce visibility, field permissions and the status workflow inside one
organization. A ticket the viewer may not see is "not found"."""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import Permission, role_has_permission
from app.modules.audit import queries as audit_queries
from app.modules.audit.models import AuditAction, AuditTargetType
from app.modules.audit.queries import EventPage
from app.modules.audit.service import AuditContext, change, record
from app.modules.incidents.models import Incident
from app.modules.notifications import rules as notification_rules
from app.modules.notifications import service as notifications
from app.modules.notifications.models import Notification
from app.modules.organizations.repository import MembershipRepository, OrganizationRepository
from app.modules.tickets import sla
from app.modules.tickets.enums import TicketCategory, TicketPriority, TicketStatus
from app.modules.tickets.models import Ticket, TicketComment
from app.modules.tickets.repository import (
    CommentRepository,
    TicketFilters,
    TicketRepository,
    TicketSort,
)
from app.modules.tickets.workflow import (
    Actor,
    TicketState,
    apply_transition,
    available_transitions,
)
from app.modules.users.repository import UserDirectory, UserRepository


@dataclass(frozen=True)
class Viewer:
    """Who is acting, in which organization, and what their role allows."""

    organization_id: uuid.UUID
    user_id: uuid.UUID
    can_read_all: bool
    can_manage: bool
    can_comment_internal: bool
    request_id: str | None = None

    @property
    def audit(self) -> AuditContext:
        return AuditContext(actor_id=self.user_id, request_id=self.request_id)

    def actor_for(self, ticket: Ticket) -> Actor | None:
        if self.can_manage:
            return Actor.STAFF
        if ticket.requester_id == self.user_id:
            return Actor.REQUESTER
        return None


@dataclass(frozen=True)
class TicketView:
    ticket: Ticket
    users: UserDirectory
    available_transitions: list[TicketStatus]
    # Created by this change (the route announces them after the commit).
    notifications: tuple[Notification, ...] = ()
    # The incident the ticket is part of (number, title, status are shown even
    # to the requester).
    incident: Incident | None = None


async def incidents_by_id(
    session: AsyncSession, organization_id: uuid.UUID, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, Incident]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await session.scalars(
        select(Incident).where(Incident.organization_id == organization_id, Incident.id.in_(wanted))
    )
    return {incident.id: incident for incident in rows}


@dataclass(frozen=True)
class CommentView:
    comment: TicketComment
    users: UserDirectory
    # Set for a newly added comment (its ticket may have changed status too).
    ticket: Ticket | None = None
    notifications: tuple[Notification, ...] = ()


@dataclass(frozen=True)
class TicketChanges:
    """Fields of a PATCH. Only names in `fields` change; None clears nullable ones."""

    fields: frozenset[str]
    title: str | None = None
    description: str | None = None
    category: TicketCategory | None = None
    affected_service: str | None = None
    priority: TicketPriority | None = None
    assignee_id: uuid.UUID | None = None
    status: TicketStatus | None = None


STAFF_FIELDS = frozenset({"category", "affected_service", "priority", "assignee_id"})
TEXT_FIELDS = frozenset({"title", "description"})


def _not_found() -> NotFoundError:
    return NotFoundError("Ticket not found.", code="TICKET_NOT_FOUND")


def _closed() -> ConflictError:
    return ConflictError("TICKET_CLOSED", "This ticket is closed.")


def _now() -> datetime:
    return datetime.now(UTC)


def _state(ticket: Ticket, *, has_assignee: bool | None = None) -> TicketState:
    return TicketState(
        status=ticket.status,
        has_assignee=ticket.assignee_id is not None if has_assignee is None else has_assignee,
        resolved_at=ticket.resolved_at,
        closed_at=ticket.closed_at,
    )


def sla_state(ticket: Ticket) -> sla.SlaState:
    return sla.SlaState(
        first_response_due_at=ticket.first_response_due_at,
        resolution_due_at=ticket.resolution_due_at,
        first_responded_at=ticket.first_responded_at,
        paused_at=ticket.sla_paused_at,
        response_breached_at=ticket.response_breached_at,
        resolution_breached_at=ticket.resolution_breached_at,
    )


def _set_sla(ticket: Ticket, state: sla.SlaState) -> None:
    ticket.first_response_due_at = state.first_response_due_at
    ticket.resolution_due_at = state.resolution_due_at
    ticket.first_responded_at = state.first_responded_at
    ticket.sla_paused_at = state.paused_at
    ticket.response_breached_at = state.response_breached_at
    ticket.resolution_breached_at = state.resolution_breached_at


def _transitions_for(viewer: Viewer, ticket: Ticket) -> list[TicketStatus]:
    actor = viewer.actor_for(ticket)
    if actor is None:
        return []
    allowed = available_transitions(_state(ticket), actor)
    return [status for status in TicketStatus if status in allowed]


async def _view(session: AsyncSession, viewer: Viewer, ticket: Ticket) -> TicketView:
    users = await UserRepository(session).directory([ticket.requester_id, ticket.assignee_id])
    incidents = await incidents_by_id(session, ticket.organization_id, [ticket.incident_id])
    incident = None if ticket.incident_id is None else incidents.get(ticket.incident_id)
    return TicketView(ticket, users, _transitions_for(viewer, ticket), incident=incident)


async def _visible_ticket(
    session: AsyncSession, viewer: Viewer, number: int, *, for_update: bool = False
) -> Ticket:
    ticket = await TicketRepository(session).get_by_number(
        viewer.organization_id, number, for_update=for_update
    )
    if ticket is None or not (viewer.can_read_all or ticket.requester_id == viewer.user_id):
        raise _not_found()
    return ticket


async def _ensure_assignable(session: AsyncSession, viewer: Viewer, user_id: uuid.UUID) -> None:
    membership = await MembershipRepository(session).get_for_user(viewer.organization_id, user_id)
    if membership is None or not role_has_permission(membership.role, Permission.TICKET_MANAGE):
        raise AppError(
            422,
            "INVALID_ASSIGNEE",
            "The assignee must be a support agent or admin of this organization.",
        )


# --- tickets -----------------------------------------------------------------------


async def create_ticket(
    session: AsyncSession,
    viewer: Viewer,
    *,
    title: str,
    description: str,
    category: TicketCategory | None,
    affected_service: str | None,
    priority: TicketPriority | None,
) -> TicketView:
    if priority is not None and not viewer.can_manage:
        raise ForbiddenError("Only support staff can set the priority.")
    # Serialise numbering within the organization.
    await OrganizationRepository(session).get(viewer.organization_id, for_update=True)
    now = _now()
    final_priority = priority or TicketPriority.MEDIUM
    deadlines = sla.initial(now, final_priority)
    ticket = Ticket(
        organization_id=viewer.organization_id,
        number=await TicketRepository(session).next_number(viewer.organization_id),
        requester_id=viewer.user_id,
        title=title,
        description=description,
        category=category,
        affected_service=affected_service,
        priority=final_priority,
        status=TicketStatus.OPEN,
        created_at=now,
        first_response_due_at=deadlines.first_response_due_at,
        resolution_due_at=deadlines.resolution_due_at,
    )
    session.add(ticket)
    await session.flush()
    _record(
        session,
        viewer,
        ticket,
        AuditAction.TICKET_CREATED,
        {
            "number": ticket.number,
            "priority": ticket.priority.value,
            "category": None if category is None else category.value,
        },
    )
    await session.flush()
    await session.refresh(ticket)
    return await _view(session, viewer, ticket)


def _record(
    session: AsyncSession,
    viewer: Viewer,
    ticket: Ticket,
    action: AuditAction,
    changes: dict[str, object],
) -> None:
    record(
        session,
        viewer.audit,
        organization_id=ticket.organization_id,
        action=action,
        target_type=AuditTargetType.TICKET,
        target_id=ticket.id,
        changes=changes,
    )


def _record_status(
    session: AsyncSession, viewer: Viewer, ticket: Ticket, before: TicketStatus
) -> None:
    if ticket.status is not before:
        _record(
            session,
            viewer,
            ticket,
            AuditAction.TICKET_STATUS_CHANGED,
            {"status": change(before.value, ticket.status.value)},
        )


def _field_changes(ticket: Ticket, changes: "TicketChanges") -> dict[str, object]:
    """What a PATCH changes besides assignee and status. Ticket text is never
    recorded, only that it changed."""
    recorded: dict[str, object] = {}
    for name, key in (
        ("title", "title"),
        ("description", "description"),
        ("affected_service", "affectedService"),
    ):
        if name in changes.fields and getattr(changes, name) != getattr(ticket, name):
            recorded[key] = {"changed": True}
    if "priority" in changes.fields and changes.priority not in (None, ticket.priority):
        recorded["priority"] = change(ticket.priority.value, changes.priority)
    if "category" in changes.fields and changes.category != ticket.category:
        recorded["category"] = change(ticket.category, changes.category)
    return recorded


async def list_tickets(
    session: AsyncSession,
    viewer: Viewer,
    filters: TicketFilters,
    *,
    sort: TicketSort,
    offset: int,
    limit: int,
) -> tuple[list[TicketView], int]:
    if not viewer.can_read_all:
        filters = replace(filters, requester_id=viewer.user_id)
    repository = TicketRepository(session)
    tickets, total = await repository.page(
        viewer.organization_id, filters, sort=sort, offset=offset, limit=limit, now=_now()
    )
    users = await UserRepository(session).directory(
        user_id for ticket in tickets for user_id in (ticket.requester_id, ticket.assignee_id)
    )
    incidents = await incidents_by_id(
        session, viewer.organization_id, (t.incident_id for t in tickets)
    )
    views = [
        TicketView(
            t,
            users,
            _transitions_for(viewer, t),
            incident=None if t.incident_id is None else incidents.get(t.incident_id),
        )
        for t in tickets
    ]
    return views, total


async def ticket_history(
    session: AsyncSession, viewer: Viewer, number: int, *, offset: int, limit: int
) -> EventPage:
    """Status, assignee and field events of a ticket the viewer can see, oldest first."""
    ticket = await _visible_ticket(session, viewer, number)
    return await audit_queries.ticket_history(
        session, viewer.organization_id, ticket.id, offset=offset, limit=limit
    )


async def get_ticket(session: AsyncSession, viewer: Viewer, number: int) -> TicketView:
    return await _view(session, viewer, await _visible_ticket(session, viewer, number))


async def update_ticket(
    session: AsyncSession,
    viewer: Viewer,
    number: int,
    changes: TicketChanges,
    *,
    fields_action: AuditAction = AuditAction.TICKET_UPDATED,
    audit_details: Mapping[str, object] | None = None,
) -> TicketView:
    """Apply a PATCH as one change, under a lock on the ticket row.

    Field changes are audited as `fields_action` (with `audit_details` added), so
    a change that came from an AI suggestion is recorded as such."""
    ticket = await _visible_ticket(session, viewer, number, for_update=True)
    actor = viewer.actor_for(ticket)

    if changes.fields - {"status"} and ticket.status is TicketStatus.CLOSED:
        raise _closed()
    if changes.fields & STAFF_FIELDS and not viewer.can_manage:
        raise ForbiddenError("Only support staff can change these fields.")
    if changes.fields & TEXT_FIELDS and not viewer.can_manage:
        if actor is not Actor.REQUESTER:
            raise ForbiddenError()
        if ticket.status is not TicketStatus.OPEN:
            raise ConflictError(
                "TICKET_NOT_EDITABLE",
                "The title and description can be changed only while the ticket is OPEN.",
            )

    assignee_id = ticket.assignee_id
    if "assignee_id" in changes.fields:
        assignee_id = changes.assignee_id
        if assignee_id is not None and assignee_id != ticket.assignee_id:
            await _ensure_assignable(session, viewer, assignee_id)

    now = _now()
    status_result = None
    if "status" in changes.fields and changes.status is not None:
        if actor is None:
            raise ForbiddenError()
        status_result = apply_transition(
            _state(ticket, has_assignee=assignee_id is not None),
            changes.status,
            actor,
            now=now,
        )

    final_status = ticket.status if status_result is None else status_result.status
    if final_status is TicketStatus.IN_PROGRESS and assignee_id is None:
        raise ConflictError("ASSIGNEE_REQUIRED", "A ticket IN_PROGRESS must keep an assignee.")

    updated = _field_changes(ticket, changes)
    if updated:
        _record(session, viewer, ticket, fields_action, {**(audit_details or {}), **updated})
    if assignee_id != ticket.assignee_id:
        _record(
            session,
            viewer,
            ticket,
            AuditAction.TICKET_ASSIGNEE_CHANGED,
            {"assigneeId": change(ticket.assignee_id, assignee_id)},
        )
    status_before = ticket.status
    assignee_before = ticket.assignee_id
    priority_before = ticket.priority

    if "title" in changes.fields and changes.title is not None:
        ticket.title = changes.title
    if "description" in changes.fields and changes.description is not None:
        ticket.description = changes.description
    if "category" in changes.fields:
        ticket.category = changes.category
    if "affected_service" in changes.fields:
        ticket.affected_service = changes.affected_service
    if "priority" in changes.fields and changes.priority is not None:
        ticket.priority = changes.priority
    ticket.assignee_id = assignee_id
    if status_result is not None:
        ticket.status = status_result.status
        ticket.resolved_at = status_result.resolved_at
        ticket.closed_at = status_result.closed_at
    _record_status(session, viewer, ticket, status_before)
    deadlines = sla.change_priority(
        sla_state(ticket),
        created_at=ticket.created_at,
        before=priority_before,
        after=ticket.priority,
        now=now,
    )
    _set_sla(
        ticket,
        sla.change_status(
            deadlines,
            before=status_before,
            after=ticket.status,
            by_staff=viewer.can_manage,
            now=now,
        ),
    )

    planned = notification_rules.for_assignment(
        viewer.user_id, assignee_before, ticket.assignee_id
    ) + notification_rules.for_status(
        viewer.user_id,
        actor_is_staff=viewer.can_manage,
        requester_id=ticket.requester_id,
        assignee_id=ticket.assignee_id,
        before=status_before,
        after=ticket.status,
    )
    created = await notifications.notify(session, ticket, viewer.user_id, planned)

    await session.flush()
    await session.refresh(ticket)
    view = await _view(session, viewer, ticket)
    return replace(view, notifications=tuple(created))


# --- comments ----------------------------------------------------------------------


async def list_comments(
    session: AsyncSession, viewer: Viewer, number: int, *, offset: int, limit: int
) -> tuple[list[CommentView], int]:
    ticket = await _visible_ticket(session, viewer, number)
    comments, total = await CommentRepository(session).page(
        viewer.organization_id,
        ticket.id,
        include_internal=viewer.can_comment_internal,
        offset=offset,
        limit=limit,
    )
    users = await UserRepository(session).directory(c.author_id for c in comments)
    return [CommentView(c, users) for c in comments], total


async def add_comment(
    session: AsyncSession, viewer: Viewer, number: int, *, body: str, is_internal: bool
) -> CommentView:
    """Add a comment. A requester's public reply to a ticket WAITING_FOR_EMPLOYEE
    sends it back to work (IN_PROGRESS, or OPEN when unassigned)."""
    if is_internal and not viewer.can_comment_internal:
        raise ForbiddenError("Only support staff can write internal comments.")
    ticket = await _visible_ticket(session, viewer, number, for_update=True)
    if ticket.status is TicketStatus.CLOSED:
        raise _closed()

    comment = TicketComment(
        organization_id=viewer.organization_id,
        ticket_id=ticket.id,
        author_id=viewer.user_id,
        body=body,
        is_internal=is_internal,
    )
    session.add(comment)
    now = _now()

    if (
        not is_internal
        and ticket.requester_id == viewer.user_id
        and ticket.status is TicketStatus.WAITING_FOR_EMPLOYEE
    ):
        result = apply_transition(
            _state(ticket), TicketStatus.IN_PROGRESS, Actor.REQUESTER, now=now
        )
        status_before = ticket.status
        ticket.status = result.status
        ticket.resolved_at = result.resolved_at
        ticket.closed_at = result.closed_at
        _record_status(session, viewer, ticket, status_before)
        _set_sla(
            ticket,
            sla.change_status(
                sla_state(ticket),
                before=status_before,
                after=ticket.status,
                by_staff=False,
                now=now,
            ),
        )
    elif not is_internal and viewer.can_manage:
        # A public staff comment is a response (an internal note is not).
        _set_sla(ticket, sla.responded(sla_state(ticket), now=now))

    # A reply that also moves the ticket back to work is one notification (the
    # comment), not two.
    planned = notification_rules.for_comment(
        viewer.user_id,
        requester_id=ticket.requester_id,
        assignee_id=ticket.assignee_id,
        is_internal=is_internal,
    )
    created = await notifications.notify(session, ticket, viewer.user_id, planned)

    await session.flush()
    await session.refresh(comment)
    users = await UserRepository(session).directory([comment.author_id])
    return CommentView(comment, users, ticket, tuple(created))
