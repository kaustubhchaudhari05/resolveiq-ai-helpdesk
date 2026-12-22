"""Incident endpoints (support staff). The organization comes from
X-Organization-Id; incidents are addressed by their per-organization number."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import Field, model_validator

from app.api.dependencies.database import DbSession
from app.api.dependencies.realtime import EventsDep
from app.api.dependencies.tenancy import TenantContext, require
from app.api.routes.tickets import (
    PageNumber,
    PageSize,
    RequestModel,
    TicketNumber,
    TicketPage,
    TicketSummaryOut,
    viewer_of,
)
from app.api.schemas import ApiModel, UserOut
from app.core.permissions import Permission
from app.modules.incidents import service
from app.modules.incidents.enums import IncidentSeverity, IncidentStatus
from app.modules.incidents.models import (
    AFFECTED_SERVICE_MAX_LENGTH,
    DESCRIPTION_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)
from app.modules.realtime import domain as realtime

router = APIRouter(tags=["incidents"])

IncidentNumber = Annotated[int, Path(ge=1, le=2_147_483_647)]
Reader = Annotated[TenantContext, Depends(require(Permission.INCIDENT_READ))]
Manager = Annotated[TenantContext, Depends(require(Permission.INCIDENT_MANAGE))]

Title = Annotated[str, Field(min_length=1, max_length=TITLE_MAX_LENGTH)]
Description = Annotated[str, Field(min_length=1, max_length=DESCRIPTION_MAX_LENGTH)]
AffectedService = Annotated[str, Field(min_length=1, max_length=AFFECTED_SERVICE_MAX_LENGTH)]


# --- schemas -----------------------------------------------------------------------


class CreateIncidentRequest(RequestModel):
    title: Title
    description: Description
    affected_service: AffectedService | None = None
    severity: IncidentSeverity = IncidentSeverity.SEV3
    owner_id: uuid.UUID | None = None


NOT_NULLABLE = ("title", "description", "severity", "status")


class UpdateIncidentRequest(RequestModel):
    title: Title | None = None
    description: Description | None = None
    affected_service: AffectedService | None = None
    severity: IncidentSeverity | None = None
    owner_id: uuid.UUID | None = None
    status: IncidentStatus | None = None
    # With status RESOLVED: also resolve every open linked ticket.
    resolve_linked_tickets: bool = False

    @model_validator(mode="after")
    def _reject_null(self) -> "UpdateIncidentRequest":
        for name in NOT_NULLABLE:
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self

    def changes(self) -> service.IncidentChanges:
        return service.IncidentChanges(
            fields=frozenset(self.model_fields_set - {"resolve_linked_tickets"}),
            title=self.title,
            description=self.description,
            affected_service=self.affected_service,
            severity=self.severity,
            owner_id=self.owner_id,
            status=self.status,
        )


class LinkTicketsRequest(RequestModel):
    ticket_numbers: Annotated[
        list[Annotated[int, Field(ge=1, le=2_147_483_647)]],
        Field(min_length=1, max_length=service.MAX_LINK),
    ]


class IncidentSummaryOut(ApiModel):
    id: uuid.UUID
    number: int
    title: str
    affected_service: str | None
    severity: IncidentSeverity
    status: IncidentStatus
    owner: UserOut | None
    created_by: UserOut | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    linked_ticket_count: int
    open_ticket_count: int

    @classmethod
    def of(cls, view: service.IncidentView) -> "IncidentSummaryOut":
        i = view.incident
        return cls(
            id=i.id,
            number=i.number,
            title=i.title,
            affected_service=i.affected_service,
            severity=i.severity,
            status=i.status,
            owner=UserOut.maybe(view.users.get(i.owner_id)),
            created_by=UserOut.maybe(view.users.get(i.created_by_id)),
            created_at=i.created_at,
            updated_at=i.updated_at,
            resolved_at=i.resolved_at,
            linked_ticket_count=view.linked_tickets,
            open_ticket_count=view.open_tickets,
        )


class IncidentOut(IncidentSummaryOut):
    description: str

    @classmethod
    def of(cls, view: service.IncidentView) -> "IncidentOut":
        return cls(
            **IncidentSummaryOut.of(view).model_dump(), description=view.incident.description
        )


class IncidentUpdateOut(IncidentOut):
    # Tickets moved to RESOLVED with the incident (resolveLinkedTickets).
    resolved_ticket_numbers: list[int]


class IncidentPage(ApiModel):
    items: list[IncidentSummaryOut]
    total: int
    page: int
    page_size: int


class SuggestedTickets(ApiModel):
    items: list[TicketSummaryOut]


# --- routes ------------------------------------------------------------------------


@router.post("/incidents", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
async def create_incident(
    body: CreateIncidentRequest, tenant: Manager, session: DbSession, events: EventsDep
) -> IncidentOut:
    view = await service.create_incident(
        session,
        viewer_of(tenant),
        title=body.title,
        description=body.description,
        affected_service=body.affected_service,
        severity=body.severity,
        owner_id=body.owner_id,
    )
    events.publish(realtime.incident_changed(view.incident))
    return IncidentOut.of(view)


@router.get("/incidents", response_model=IncidentPage)
async def list_incidents(
    tenant: Reader,
    session: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    status_filter: Annotated[list[IncidentStatus] | None, Query(alias="status")] = None,
) -> IncidentPage:
    """Newest first, with the number of linked and open linked tickets."""
    views, total = await service.list_incidents(
        session,
        viewer_of(tenant),
        statuses=status_filter or (),
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return IncidentPage(
        items=[IncidentSummaryOut.of(v) for v in views],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/incidents/{number}", response_model=IncidentOut)
async def get_incident(number: IncidentNumber, tenant: Reader, session: DbSession) -> IncidentOut:
    return IncidentOut.of(await service.get_incident(session, viewer_of(tenant), number))


@router.patch("/incidents/{number}", response_model=IncidentUpdateOut)
async def update_incident(
    number: IncidentNumber,
    body: UpdateIncidentRequest,
    tenant: Manager,
    session: DbSession,
    events: EventsDep,
) -> IncidentUpdateOut:
    """Fields and status in one change. `resolveLinkedTickets` (only together
    with status RESOLVED) resolves every open linked ticket as staff would."""
    result = await service.update_incident(
        session,
        viewer_of(tenant),
        number,
        body.changes(),
        resolve_linked_tickets=body.resolve_linked_tickets,
    )
    events.publish(
        realtime.incident_changed(result.view.incident),
        *(realtime.ticket_changed(v.ticket) for v in result.resolved),
        *realtime.notifications_created(result.notifications),
    )
    return IncidentUpdateOut(
        **IncidentOut.of(result.view).model_dump(),
        resolved_ticket_numbers=[v.ticket.number for v in result.resolved],
    )


@router.get("/incidents/{number}/tickets", response_model=TicketPage)
async def linked_tickets(
    number: IncidentNumber,
    tenant: Reader,
    session: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> TicketPage:
    views, total = await service.linked_tickets(
        session, viewer_of(tenant), number, offset=(page - 1) * page_size, limit=page_size
    )
    return TicketPage(
        items=[TicketSummaryOut.of(v) for v in views],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/incidents/{number}/tickets", response_model=IncidentOut)
async def link_tickets(
    number: IncidentNumber,
    body: LinkTicketsRequest,
    tenant: Manager,
    session: DbSession,
    events: EventsDep,
) -> IncidentOut:
    """All or nothing: 404 lists unknown numbers, 409 those in another incident."""
    result = await service.link_tickets(session, viewer_of(tenant), number, body.ticket_numbers)
    events.publish(
        realtime.incident_changed(result.view.incident),
        *(realtime.ticket_changed(t) for t in result.changed),
    )
    return IncidentOut.of(result.view)


@router.delete(
    "/incidents/{number}/tickets/{ticket_number}", status_code=status.HTTP_204_NO_CONTENT
)
async def unlink_ticket(
    number: IncidentNumber,
    ticket_number: TicketNumber,
    tenant: Manager,
    session: DbSession,
    events: EventsDep,
) -> Response:
    result = await service.unlink_ticket(session, viewer_of(tenant), number, ticket_number)
    events.publish(
        realtime.incident_changed(result.view.incident),
        *(realtime.ticket_changed(t) for t in result.changed),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/incidents/{number}/suggested-tickets", response_model=SuggestedTickets)
async def suggested_tickets(
    number: IncidentNumber, tenant: Reader, session: DbSession
) -> SuggestedTickets:
    """Open, unlinked tickets with the same affected service, created within
    48 h of the incident (no AI)."""
    views = await service.suggested_tickets(session, viewer_of(tenant), number)
    return SuggestedTickets(items=[TicketSummaryOut.of(v) for v in views])
