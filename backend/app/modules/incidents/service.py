"""Incident use cases. Routes allow only staff (`incident:read`/`incident:manage`);
every query is constrained by the caller's organization. Incidents are
addressed by their per-organization number."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.core.permissions import Permission, role_has_permission
from app.modules.audit.models import AuditAction, AuditTargetType
from app.modules.audit.service import AuditContext, change, record
from app.modules.incidents.enums import IncidentSeverity, IncidentStatus
from app.modules.incidents.models import Incident
from app.modules.notifications.models import Notification
from app.modules.organizations.repository import MembershipRepository, OrganizationRepository
from app.modules.tickets import service as tickets
from app.modules.tickets.enums import TicketStatus
from app.modules.tickets.models import Ticket
from app.modules.tickets.repository import TicketFilters, TicketSort
from app.modules.tickets.sla import DONE_STATUSES
from app.modules.users.repository import UserDirectory, UserRepository

# Tickets linked in one request.
MAX_LINK = 50
# Suggested tickets: created this close to the incident's start.
SUGGESTION_WINDOW = timedelta(hours=48)
MAX_SUGGESTIONS = 20


@dataclass(frozen=True)
class IncidentView:
    incident: Incident
    users: UserDirectory
    linked_tickets: int
    open_tickets: int


@dataclass(frozen=True)
class IncidentChanges:
    """Fields of a PATCH. Only names in `fields` change; None clears nullable ones."""

    fields: frozenset[str]
    title: str | None = None
    description: str | None = None
    affected_service: str | None = None
    severity: IncidentSeverity | None = None
    owner_id: uuid.UUID | None = None
    status: IncidentStatus | None = None


@dataclass(frozen=True)
class UpdateResult:
    view: IncidentView
    # Tickets moved to RESOLVED with the incident, and what that changed.
    resolved: list[tickets.TicketView] = field(default_factory=list)

    @property
    def notifications(self) -> list[Notification]:
        return [n for view in self.resolved for n in view.notifications]


@dataclass(frozen=True)
class LinkResult:
    view: IncidentView
    # Tickets whose incident changed (the route announces them).
    changed: list[Ticket]


def _not_found() -> NotFoundError:
    return NotFoundError("Incident not found.", code="INCIDENT_NOT_FOUND")


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(viewer: tickets.Viewer) -> AuditContext:
    return viewer.audit


async def _get(
    session: AsyncSession, organization_id: uuid.UUID, number: int, *, for_update: bool = False
) -> Incident:
    query = select(Incident).where(
        Incident.organization_id == organization_id, Incident.number == number
    )
    if for_update:
        query = query.with_for_update()
    incident = await session.scalar(query)
    if incident is None:
        raise _not_found()
    return incident


async def _counts(
    session: AsyncSession, organization_id: uuid.UUID, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, int]]:
    """Linked and open (not resolved or closed) tickets per incident."""
    if not ids:
        return {}
    open_ticket = case((Ticket.status.not_in(DONE_STATUSES), 1), else_=0)
    rows = await session.execute(
        select(Ticket.incident_id, func.count(), func.sum(open_ticket))
        .where(Ticket.organization_id == organization_id, Ticket.incident_id.in_(ids))
        .group_by(Ticket.incident_id)
    )
    return {
        incident_id: (int(total), int(open_count or 0))
        for incident_id, total, open_count in rows
        if incident_id is not None
    }


async def _views(session: AsyncSession, incidents: Sequence[Incident]) -> list[IncidentView]:
    if not incidents:
        return []
    organization_id = incidents[0].organization_id
    counts = await _counts(session, organization_id, [i.id for i in incidents])
    users = await UserRepository(session).directory(
        user_id for i in incidents for user_id in (i.owner_id, i.created_by_id)
    )
    return [IncidentView(i, users, *counts.get(i.id, (0, 0))) for i in incidents]


async def _view(session: AsyncSession, incident: Incident) -> IncidentView:
    [view] = await _views(session, [incident])
    return view


async def _ensure_owner(
    session: AsyncSession, organization_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    membership = await MembershipRepository(session).get_for_user(organization_id, user_id)
    if membership is None or not role_has_permission(membership.role, Permission.INCIDENT_MANAGE):
        raise AppError(
            422,
            "INVALID_OWNER",
            "The owner must be a support agent or admin of this organization.",
        )


def _record(
    session: AsyncSession,
    viewer: tickets.Viewer,
    incident: Incident,
    action: AuditAction,
    changes: dict[str, object],
) -> None:
    record(
        session,
        _audit(viewer),
        organization_id=incident.organization_id,
        action=action,
        target_type=AuditTargetType.INCIDENT,
        target_id=incident.id,
        changes=changes,
    )


# --- incidents ---------------------------------------------------------------------


async def create_incident(
    session: AsyncSession,
    viewer: tickets.Viewer,
    *,
    title: str,
    description: str,
    affected_service: str | None,
    severity: IncidentSeverity,
    owner_id: uuid.UUID | None,
) -> IncidentView:
    if owner_id is not None:
        await _ensure_owner(session, viewer.organization_id, owner_id)
    # Serialise numbering within the organization (the same lock as tickets).
    await OrganizationRepository(session).get(viewer.organization_id, for_update=True)
    highest = await session.scalar(
        select(func.max(Incident.number)).where(Incident.organization_id == viewer.organization_id)
    )
    incident = Incident(
        organization_id=viewer.organization_id,
        number=int(highest or 0) + 1,
        title=title,
        description=description,
        affected_service=affected_service,
        severity=severity,
        status=IncidentStatus.INVESTIGATING,
        owner_id=owner_id,
        created_by_id=viewer.user_id,
    )
    session.add(incident)
    await session.flush()
    _record(
        session,
        viewer,
        incident,
        AuditAction.INCIDENT_CREATED,
        {
            "number": incident.number,
            "severity": severity.value,
            "ownerId": None if owner_id is None else str(owner_id),
        },
    )
    await session.flush()
    await session.refresh(incident)
    return await _view(session, incident)


async def list_incidents(
    session: AsyncSession,
    viewer: tickets.Viewer,
    *,
    statuses: Sequence[IncidentStatus],
    offset: int,
    limit: int,
) -> tuple[list[IncidentView], int]:
    """Newest first."""
    conditions = [Incident.organization_id == viewer.organization_id]
    if statuses:
        conditions.append(Incident.status.in_(statuses))
    total = int(
        await session.scalar(select(func.count()).select_from(Incident).where(*conditions)) or 0
    )
    rows = await session.scalars(
        select(Incident)
        .where(*conditions)
        .order_by(Incident.number.desc())
        .offset(offset)
        .limit(limit)
    )
    return await _views(session, list(rows)), total


async def get_incident(session: AsyncSession, viewer: tickets.Viewer, number: int) -> IncidentView:
    return await _view(session, await _get(session, viewer.organization_id, number))


def _field_changes(incident: Incident, changes: IncidentChanges) -> dict[str, object]:
    """What a PATCH changes besides the status. Text only as {"changed": true}."""
    recorded: dict[str, object] = {}
    for name, key in (
        ("title", "title"),
        ("description", "description"),
        ("affected_service", "affectedService"),
    ):
        if name in changes.fields and getattr(changes, name) != getattr(incident, name):
            recorded[key] = {"changed": True}
    if "severity" in changes.fields and changes.severity not in (None, incident.severity):
        recorded["severity"] = change(incident.severity.value, changes.severity)
    if "owner_id" in changes.fields and changes.owner_id != incident.owner_id:
        recorded["ownerId"] = change(incident.owner_id, changes.owner_id)
    return recorded


async def update_incident(
    session: AsyncSession,
    viewer: tickets.Viewer,
    number: int,
    changes: IncidentChanges,
    *,
    resolve_linked_tickets: bool = False,
) -> UpdateResult:
    """Apply a PATCH under a lock on the incident row. With
    `resolve_linked_tickets` (only when the status becomes RESOLVED), every open
    linked ticket moves to RESOLVED through the normal ticket update: same
    rules, audit and notifications as if staff resolved it by hand."""
    incident = await _get(session, viewer.organization_id, number, for_update=True)
    becomes_resolved = (
        changes.status is IncidentStatus.RESOLVED and incident.status is not IncidentStatus.RESOLVED
    )
    if resolve_linked_tickets and not becomes_resolved:
        raise AppError(
            422,
            "RESOLVE_REQUIRES_STATUS",
            "Linked tickets can be resolved only when the incident is being resolved.",
        )
    if (
        "owner_id" in changes.fields
        and changes.owner_id is not None
        and changes.owner_id != incident.owner_id
    ):
        await _ensure_owner(session, viewer.organization_id, changes.owner_id)

    updated = _field_changes(incident, changes)
    if updated:
        _record(session, viewer, incident, AuditAction.INCIDENT_UPDATED, updated)
    if "title" in changes.fields and changes.title is not None:
        incident.title = changes.title
    if "description" in changes.fields and changes.description is not None:
        incident.description = changes.description
    if "affected_service" in changes.fields:
        incident.affected_service = changes.affected_service
    if "severity" in changes.fields and changes.severity is not None:
        incident.severity = changes.severity
    if "owner_id" in changes.fields:
        incident.owner_id = changes.owner_id
    if changes.status is not None and changes.status is not incident.status:
        _record(
            session,
            viewer,
            incident,
            AuditAction.INCIDENT_STATUS_CHANGED,
            {"status": change(incident.status.value, changes.status.value)},
        )
        incident.status = changes.status
        incident.resolved_at = _now() if changes.status is IncidentStatus.RESOLVED else None

    resolved: list[tickets.TicketView] = []
    if resolve_linked_tickets:
        open_numbers = await session.scalars(
            select(Ticket.number)
            .where(
                Ticket.organization_id == viewer.organization_id,
                Ticket.incident_id == incident.id,
                Ticket.status.not_in(DONE_STATUSES),
            )
            .order_by(Ticket.number)
        )
        for ticket_number in list(open_numbers):
            resolved.append(
                await tickets.update_ticket(
                    session,
                    viewer,
                    ticket_number,
                    tickets.TicketChanges(
                        fields=frozenset({"status"}), status=TicketStatus.RESOLVED
                    ),
                )
            )

    await session.flush()
    await session.refresh(incident)
    return UpdateResult(await _view(session, incident), resolved)


# --- linked tickets ----------------------------------------------------------------


def _record_link(
    session: AsyncSession,
    viewer: tickets.Viewer,
    ticket: Ticket,
    before: int | None,
    after: int | None,
) -> None:
    record(
        session,
        _audit(viewer),
        organization_id=ticket.organization_id,
        action=AuditAction.TICKET_INCIDENT_CHANGED,
        target_type=AuditTargetType.TICKET,
        target_id=ticket.id,
        changes={"incidentNumber": change(before, after)},
    )


async def link_tickets(
    session: AsyncSession, viewer: tickets.Viewer, number: int, ticket_numbers: Sequence[int]
) -> LinkResult:
    """Link tickets to the incident. All or nothing: a missing ticket is 404, a
    ticket in another incident 409. Already linked tickets are left as they are."""
    incident = await _get(session, viewer.organization_id, number, for_update=True)
    wanted = sorted(set(ticket_numbers))
    rows = await session.scalars(
        select(Ticket)
        .where(Ticket.organization_id == viewer.organization_id, Ticket.number.in_(wanted))
        .order_by(Ticket.number)
        .with_for_update()
    )
    found = list(rows)
    missing = sorted(set(wanted) - {t.number for t in found})
    if missing:
        raise AppError(404, "TICKET_NOT_FOUND", "Ticket not found.", {"ticketNumbers": missing})
    elsewhere = sorted(
        t.number for t in found if t.incident_id is not None and t.incident_id != incident.id
    )
    if elsewhere:
        raise AppError(
            409,
            "TICKET_IN_OTHER_INCIDENT",
            "Some tickets are already part of another incident.",
            {"ticketNumbers": elsewhere},
        )
    changed = [t for t in found if t.incident_id is None]
    for ticket in changed:
        _record_link(session, viewer, ticket, None, incident.number)
        ticket.incident_id = incident.id
    await session.flush()
    for ticket in changed:
        await session.refresh(ticket)
    return LinkResult(await _view(session, incident), changed)


async def unlink_ticket(
    session: AsyncSession, viewer: tickets.Viewer, number: int, ticket_number: int
) -> LinkResult:
    incident = await _get(session, viewer.organization_id, number, for_update=True)
    ticket = await session.scalar(
        select(Ticket)
        .where(
            Ticket.organization_id == viewer.organization_id,
            Ticket.number == ticket_number,
            Ticket.incident_id == incident.id,
        )
        .with_for_update()
    )
    if ticket is None:
        raise NotFoundError("This ticket is not part of the incident.", code="TICKET_NOT_LINKED")
    _record_link(session, viewer, ticket, incident.number, None)
    ticket.incident_id = None
    await session.flush()
    await session.refresh(ticket)
    return LinkResult(await _view(session, incident), [ticket])


async def linked_tickets(
    session: AsyncSession, viewer: tickets.Viewer, number: int, *, offset: int, limit: int
) -> tuple[list[tickets.TicketView], int]:
    incident = await _get(session, viewer.organization_id, number)
    return await tickets.list_tickets(
        session,
        viewer,
        TicketFilters(incident_id=incident.id),
        sort=TicketSort.NUMBER_DESC,
        offset=offset,
        limit=limit,
    )


async def suggested_tickets(
    session: AsyncSession, viewer: tickets.Viewer, number: int
) -> list[tickets.TicketView]:
    """Open, unlinked tickets with the incident's affected service (ignoring case
    and surrounding spaces) created within 48 h of the incident. Deterministic:
    newest first, at most MAX_SUGGESTIONS."""
    incident = await _get(session, viewer.organization_id, number)
    if incident.affected_service is None:
        return []
    service_name = func.lower(func.btrim(incident.affected_service))
    rows = await session.scalars(
        select(Ticket)
        .where(
            Ticket.organization_id == viewer.organization_id,
            Ticket.incident_id.is_(None),
            Ticket.status.not_in(DONE_STATUSES),
            func.lower(func.btrim(Ticket.affected_service)) == service_name,
            Ticket.created_at >= incident.created_at - SUGGESTION_WINDOW,
            Ticket.created_at <= incident.created_at + SUGGESTION_WINDOW,
        )
        .order_by(Ticket.created_at.desc(), Ticket.number.desc())
        .limit(MAX_SUGGESTIONS)
    )
    found = list(rows)
    users = await UserRepository(session).directory(
        user_id for t in found for user_id in (t.requester_id, t.assignee_id)
    )
    return [tickets.TicketView(t, users, []) for t in found]
