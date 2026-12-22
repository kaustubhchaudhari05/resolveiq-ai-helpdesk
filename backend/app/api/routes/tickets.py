"""Ticket and comment endpoints. The organization comes from X-Organization-Id;
tickets are addressed by their per-organization number (/tickets/42)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query, status
from pydantic import ConfigDict, Field, model_validator

from app.api.dependencies.ai import Dispatcher
from app.api.dependencies.database import DbSession
from app.api.dependencies.realtime import EventsDep
from app.api.dependencies.tenancy import Tenant, TenantContext, require
from app.api.schemas import ApiModel, UserOut
from app.core.errors import AppError
from app.core.permissions import Permission
from app.modules.ai import service as ai_service
from app.modules.audit.models import AuditAction, AuditEvent
from app.modules.incidents.enums import IncidentStatus
from app.modules.realtime import domain as realtime
from app.modules.tickets import service
from app.modules.tickets.enums import TicketCategory, TicketPriority, TicketStatus
from app.modules.tickets.models import (
    AFFECTED_SERVICE_MAX_LENGTH,
    TEXT_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    Ticket,
)
from app.modules.tickets.repository import SlaFilter, TicketFilters, TicketSort
from app.modules.users.repository import UserDirectory

router = APIRouter(tags=["tickets"])

TicketNumber = Annotated[int, Path(ge=1, le=2_147_483_647)]
PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(alias="pageSize", ge=1, le=100)]

Title = Annotated[str, Field(min_length=1, max_length=TITLE_MAX_LENGTH)]
LongText = Annotated[str, Field(min_length=1, max_length=TEXT_MAX_LENGTH)]
AffectedService = Annotated[str, Field(min_length=1, max_length=AFFECTED_SERVICE_MAX_LENGTH)]


def viewer_of(tenant: TenantContext) -> service.Viewer:
    return service.Viewer(
        organization_id=tenant.organization_id,
        user_id=tenant.current.user.id,
        can_read_all=tenant.can(Permission.TICKET_READ_ALL),
        can_manage=tenant.can(Permission.TICKET_MANAGE),
        can_comment_internal=tenant.can(Permission.COMMENT_INTERNAL),
        request_id=tenant.request_id,
    )


# --- schemas -----------------------------------------------------------------------


class RequestModel(ApiModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateTicketRequest(RequestModel):
    title: Title
    description: LongText
    category: TicketCategory | None = None
    affected_service: AffectedService | None = None
    priority: TicketPriority | None = None


NOT_NULLABLE = ("title", "description", "priority", "status")


class UpdateTicketRequest(RequestModel):
    title: Title | None = None
    description: LongText | None = None
    category: TicketCategory | None = None
    affected_service: AffectedService | None = None
    priority: TicketPriority | None = None
    assignee_id: uuid.UUID | None = None
    status: TicketStatus | None = None

    @model_validator(mode="after")
    def _reject_null(self) -> "UpdateTicketRequest":
        for name in NOT_NULLABLE:
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self

    def changes(self) -> service.TicketChanges:
        return service.TicketChanges(
            fields=frozenset(self.model_fields_set),
            title=self.title,
            description=self.description,
            category=self.category,
            affected_service=self.affected_service,
            priority=self.priority,
            assignee_id=self.assignee_id,
            status=self.status,
        )


class CreateCommentRequest(RequestModel):
    body: LongText
    is_internal: bool = False


class TicketSlaOut(ApiModel):
    """Deadlines; while `pausedAt` is set (WAITING_FOR_EMPLOYEE) the resolution
    deadline moves on by the time spent waiting."""

    first_response_due_at: datetime
    resolution_due_at: datetime
    first_responded_at: datetime | None
    paused_at: datetime | None
    response_breached: bool
    resolution_breached: bool

    @classmethod
    def of(cls, ticket: Ticket) -> "TicketSlaOut":
        return cls(
            first_response_due_at=ticket.first_response_due_at,
            resolution_due_at=ticket.resolution_due_at,
            first_responded_at=ticket.first_responded_at,
            paused_at=ticket.sla_paused_at,
            response_breached=ticket.response_breached_at is not None,
            resolution_breached=ticket.resolution_breached_at is not None,
        )


class TicketIncidentOut(ApiModel):
    """The incident a ticket is part of; also shown to the requester."""

    number: int
    title: str
    status: IncidentStatus


class TicketSummaryOut(ApiModel):
    id: uuid.UUID
    number: int
    title: str
    category: TicketCategory | None
    affected_service: str | None
    priority: TicketPriority
    status: TicketStatus
    requester: UserOut
    assignee: UserOut | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None
    sla: TicketSlaOut
    incident: TicketIncidentOut | None

    @classmethod
    def of(cls, view: service.TicketView) -> "TicketSummaryOut":
        t = view.ticket
        return cls(
            id=t.id,
            number=t.number,
            title=t.title,
            category=t.category,
            affected_service=t.affected_service,
            priority=t.priority,
            status=t.status,
            requester=UserOut.of(view.users.require(t.requester_id)),
            assignee=UserOut.maybe(view.users.get(t.assignee_id)),
            created_at=t.created_at,
            updated_at=t.updated_at,
            resolved_at=t.resolved_at,
            closed_at=t.closed_at,
            sla=TicketSlaOut.of(t),
            incident=None
            if view.incident is None
            else TicketIncidentOut(
                number=view.incident.number,
                title=view.incident.title,
                status=view.incident.status,
            ),
        )


class TicketOut(TicketSummaryOut):
    description: str
    available_transitions: list[TicketStatus]

    @classmethod
    def of(cls, view: service.TicketView) -> "TicketOut":
        summary = TicketSummaryOut.of(view).model_dump()
        return cls(
            **summary,
            description=view.ticket.description,
            available_transitions=view.available_transitions,
        )


class TicketPage(ApiModel):
    items: list[TicketSummaryOut]
    total: int
    page: int
    page_size: int


class CommentOut(ApiModel):
    id: uuid.UUID
    author: UserOut
    body: str
    is_internal: bool
    created_at: datetime

    @classmethod
    def of(cls, view: service.CommentView) -> "CommentOut":
        c = view.comment
        return cls(
            id=c.id,
            author=UserOut.of(view.users.require(c.author_id)),
            body=c.body,
            is_internal=c.is_internal,
            created_at=c.created_at,
        )


class TicketEventOut(ApiModel):
    id: uuid.UUID
    action: AuditAction
    actor: UserOut | None
    changes: dict[str, Any]
    created_at: datetime

    @classmethod
    def of(cls, event: AuditEvent, users: UserDirectory) -> "TicketEventOut":
        return cls(
            id=event.id,
            action=event.action,
            actor=UserOut.maybe(users.get(event.actor_id)),
            changes=event.changes,
            created_at=event.created_at,
        )


class TicketEventPage(ApiModel):
    items: list[TicketEventOut]
    total: int
    page: int
    page_size: int


class CommentPage(ApiModel):
    items: list[CommentOut]
    total: int
    page: int
    page_size: int


# --- routes ------------------------------------------------------------------------


@router.post("/tickets", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
async def create_ticket(
    body: CreateTicketRequest,
    tenant: Annotated[TenantContext, Depends(require(Permission.TICKET_CREATE))],
    session: DbSession,
    dispatcher: Dispatcher,
    background: BackgroundTasks,
    events: EventsDep,
) -> TicketOut:
    """The caller becomes the requester. Only staff may set `priority`.

    An AI analysis is recorded with the ticket and queued after the commit (as a
    background task, after the response); if queuing fails the ticket is still
    created and the analysis is marked FAILED."""
    view = await service.create_ticket(
        session,
        viewer_of(tenant),
        title=body.title,
        description=body.description,
        category=body.category,
        affected_service=body.affected_service,
        priority=body.priority,
    )
    analysis = ai_service.create_pending(session, view.ticket, requested_by_id=None)
    await session.flush()
    background.add_task(dispatcher.dispatch, analysis.id, request_id=tenant.request_id)
    # After the dispatch task: a failed queueing is already stored when clients reload.
    events.publish(
        realtime.ticket_changed(view.ticket), realtime.analysis_changed(view.ticket, analysis)
    )
    return TicketOut.of(view)


@router.get("/tickets", response_model=TicketPage)
async def list_tickets(
    tenant: Tenant,
    session: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    status_filter: Annotated[list[TicketStatus] | None, Query(alias="status")] = None,
    priority: Annotated[list[TicketPriority] | None, Query()] = None,
    category: Annotated[list[TicketCategory] | None, Query()] = None,
    assignee: Annotated[
        str | None,
        Query(description="`me`, `none` or a user id", max_length=36),
    ] = None,
    requester: Annotated[Literal["me"] | None, Query()] = None,
    sla: Annotated[SlaFilter | None, Query()] = None,
    sort: Annotated[TicketSort, Query()] = TicketSort.CREATED_AT_DESC,
) -> TicketPage:
    """Staff see every ticket of the organization; others only their own."""
    viewer = viewer_of(tenant)
    assignee_id, unassigned = _parse_assignee(assignee, viewer.user_id)
    filters = TicketFilters(
        statuses=status_filter or (),
        priorities=priority or (),
        categories=category or (),
        requester_id=viewer.user_id if requester == "me" else None,
        assignee_id=assignee_id,
        unassigned=unassigned,
        sla=sla,
    )
    views, total = await service.list_tickets(
        session, viewer, filters, sort=sort, offset=(page - 1) * page_size, limit=page_size
    )
    return TicketPage(
        items=[TicketSummaryOut.of(v) for v in views],
        total=total,
        page=page,
        page_size=page_size,
    )


def _parse_assignee(value: str | None, me: uuid.UUID) -> tuple[uuid.UUID | None, bool]:
    if value is None:
        return None, False
    if value == "me":
        return me, False
    if value == "none":
        return None, True
    try:
        return uuid.UUID(value), False
    except ValueError:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "The request is invalid.",
            {"fields": [{"field": "assignee", "message": "Use `me`, `none` or a user id."}]},
        ) from None


@router.get("/tickets/{number}", response_model=TicketOut)
async def get_ticket(number: TicketNumber, tenant: Tenant, session: DbSession) -> TicketOut:
    return TicketOut.of(await service.get_ticket(session, viewer_of(tenant), number))


@router.patch("/tickets/{number}", response_model=TicketOut)
async def update_ticket(
    number: TicketNumber,
    body: UpdateTicketRequest,
    tenant: Tenant,
    session: DbSession,
    events: EventsDep,
) -> TicketOut:
    """Fields, assignee and status in one change. Staff edit everything; the
    requester may edit title/description while OPEN and make requester moves."""
    view = await service.update_ticket(session, viewer_of(tenant), number, body.changes())
    events.publish(
        realtime.ticket_changed(view.ticket), *realtime.notifications_created(view.notifications)
    )
    return TicketOut.of(view)


@router.get("/tickets/{number}/comments", response_model=CommentPage)
async def list_comments(
    number: TicketNumber,
    tenant: Tenant,
    session: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> CommentPage:
    views, total = await service.list_comments(
        session, viewer_of(tenant), number, offset=(page - 1) * page_size, limit=page_size
    )
    return CommentPage(
        items=[CommentOut.of(v) for v in views], total=total, page=page, page_size=page_size
    )


@router.post(
    "/tickets/{number}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED
)
async def add_comment(
    number: TicketNumber,
    body: CreateCommentRequest,
    tenant: Tenant,
    session: DbSession,
    events: EventsDep,
) -> CommentOut:
    """A ticket.commented event tells clients to reload the comments and the
    ticket (a requester's reply can move it back to work)."""
    view = await service.add_comment(
        session, viewer_of(tenant), number, body=body.body, is_internal=body.is_internal
    )
    if view.ticket is not None:
        events.publish(
            realtime.ticket_commented(view.ticket, is_internal=body.is_internal),
            *realtime.notifications_created(view.notifications),
        )
    return CommentOut.of(view)


@router.get("/tickets/{number}/history", response_model=TicketEventPage)
async def ticket_history(
    number: TicketNumber,
    tenant: Tenant,
    session: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> TicketEventPage:
    """Who created the ticket and changed its fields, assignee and status; oldest
    first. Ticket text changes appear as `{"changed": true}`, never the text."""
    result = await service.ticket_history(
        session, viewer_of(tenant), number, offset=(page - 1) * page_size, limit=page_size
    )
    return TicketEventPage(
        items=[TicketEventOut.of(e, result.users) for e in result.events],
        total=result.total,
        page=page,
        page_size=page_size,
    )
