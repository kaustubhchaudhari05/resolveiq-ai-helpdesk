"""AI analysis of a ticket: suggestions for support staff. Nothing here changes
the ticket; applying a suggestion is a separate, audited action."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies.ai import DatabaseDep, Dispatcher
from app.api.dependencies.database import DbSession
from app.api.dependencies.tenancy import TenantContext, require
from app.api.routes.tickets import TicketNumber
from app.api.schemas import ApiModel, UserOut
from app.core.errors import AppError
from app.core.permissions import Permission
from app.modules.ai import service
from app.modules.ai.models import AnalysisStatus
from app.modules.tickets.enums import TicketCategory, TicketPriority

router = APIRouter(tags=["ai"])


class AnalysisOut(ApiModel):
    id: uuid.UUID
    status: AnalysisStatus
    category: TicketCategory | None
    affected_service: str | None
    priority: TicketPriority | None
    priority_reason: str | None
    summary: str | None
    error_code: str | None
    provider: str | None
    model: str | None
    duration_ms: int | None
    # None: started automatically when the ticket was created.
    requested_by: UserOut | None
    # The ticket was updated after the model read it.
    ticket_changed: bool
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    @classmethod
    def of(cls, view: service.AnalysisView) -> "AnalysisOut":
        a = view.analysis
        return cls(
            id=a.id,
            status=a.status,
            category=a.category,
            affected_service=a.affected_service,
            priority=a.priority,
            priority_reason=a.priority_reason,
            summary=a.summary,
            error_code=a.error_code,
            provider=a.provider,
            model=a.model,
            duration_ms=a.duration_ms,
            requested_by=UserOut.maybe(view.users.get(a.requested_by_id)),
            ticket_changed=view.ticket_changed,
            created_at=a.created_at,
            started_at=a.started_at,
            completed_at=a.completed_at,
        )


@router.get("/tickets/{number}/ai-analysis", response_model=AnalysisOut)
async def latest_analysis(
    number: TicketNumber,
    tenant: Annotated[TenantContext, Depends(require(Permission.AI_READ))],
    session: DbSession,
) -> AnalysisOut:
    """The newest analysis of the ticket, whatever its status."""
    return AnalysisOut.of(await service.latest_analysis(session, tenant.organization_id, number))


@router.post(
    "/tickets/{number}/ai-analysis",
    response_model=AnalysisOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_analysis(
    number: TicketNumber,
    tenant: Annotated[TenantContext, Depends(require(Permission.AI_REQUEST))],
    database: DatabaseDep,
    dispatcher: Dispatcher,
) -> AnalysisOut:
    """Queue a new analysis; poll GET for the result. The row is committed before
    it is queued, so the worker always finds it."""
    async with database.session() as session:
        view = await service.request_analysis(
            session, tenant.organization_id, number, requested_by_id=tenant.current.user.id
        )
    if not await dispatcher.dispatch(view.analysis.id, request_id=tenant.request_id):
        raise AppError(
            503, "AI_QUEUE_UNAVAILABLE", "AI analysis is unavailable right now. Try again later."
        )
    return AnalysisOut.of(view)
