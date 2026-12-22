"""AI analysis of a ticket and resolution recommendations from the knowledge
base: suggestions for support staff. Nothing here changes the ticket; applying a
suggestion is a separate, audited action."""

import logging
import time
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import ConfigDict, Field, field_validator

from app.api.dependencies.ai import DatabaseDep, Dispatcher
from app.api.dependencies.database import DbSession
from app.api.dependencies.knowledge import EmbedderDep, LlmDep
from app.api.dependencies.realtime import EventsDep
from app.api.dependencies.tenancy import TenantContext, require
from app.api.routes.knowledge import CitationOut, ai_failure
from app.api.routes.tickets import TicketNumber, TicketOut, viewer_of
from app.api.schemas import ApiModel, UserOut
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.core.permissions import Permission
from app.infrastructure.llm import LlmError
from app.modules.ai import service
from app.modules.ai.models import AnalysisStatus
from app.modules.knowledge import recommending, retrieval
from app.modules.knowledge.answering import AnswerStatus
from app.modules.knowledge.models import visible_visibilities
from app.modules.realtime import domain as realtime
from app.modules.realtime import events as realtime_events
from app.modules.tickets.enums import TicketCategory, TicketPriority
from app.modules.tickets.repository import TicketRepository

router = APIRouter(tags=["ai"])
logger = logging.getLogger("app.ai")

ApiField = Literal["category", "affectedService", "priority"]
FIELD_NAMES: dict[str, service.SuggestionField] = {
    "category": service.SuggestionField.CATEGORY,
    "affectedService": service.SuggestionField.AFFECTED_SERVICE,
    "priority": service.SuggestionField.PRIORITY,
}


class ApplySuggestionsRequest(ApiModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[ApiField] = Field(min_length=1, max_length=3)

    @field_validator("fields")
    @classmethod
    def _unique(cls, value: list[ApiField]) -> list[ApiField]:
        if len(set(value)) != len(value):
            raise ValueError("fields must be unique")
        return value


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
    # The ticket text the model read (title, description, affected service) was
    # edited afterwards.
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
    events: EventsDep,
) -> AnalysisOut:
    """Queue a new analysis; poll GET for the result. The row is committed before
    it is queued, so the worker always finds it."""
    async with database.session() as session:
        view = await service.request_analysis(
            session, tenant.organization_id, number, requested_by_id=tenant.current.user.id
        )
    queued = await dispatcher.dispatch(view.analysis.id, request_id=tenant.request_id)
    # Other staff on the ticket page reload (PENDING, or FAILED when not queued).
    await events.publish_now(
        realtime_events.ai_analysis_changed(
            tenant.organization_id, number, view.analysis.status.value
        )
    )
    if not queued:
        raise AppError(
            503, "AI_QUEUE_UNAVAILABLE", "AI analysis is unavailable right now. Try again later."
        )
    return AnalysisOut.of(view)


@router.post(
    "/tickets/{number}/ai-analysis/{analysis_id}/apply",
    response_model=TicketOut,
)
async def apply_suggestions(
    number: TicketNumber,
    analysis_id: uuid.UUID,
    body: ApplySuggestionsRequest,
    tenant: Annotated[TenantContext, Depends(require(Permission.AI_APPLY))],
    session: DbSession,
    events: EventsDep,
) -> TicketOut:
    """Copy chosen suggestions (category, affected service, priority) of the
    ticket's newest successful analysis onto the ticket. Status, assignee and
    closing are never set from AI. Audited as ticket.ai_suggestion_applied."""
    view = await service.apply_suggestions(
        session,
        viewer_of(tenant),
        number,
        analysis_id,
        frozenset(FIELD_NAMES[name] for name in body.fields),
    )
    events.publish(realtime.ticket_changed(view.ticket))
    return TicketOut.of(view)


class StepOut(ApiModel):
    text: str
    # Numbers of the citations (below) this step is based on.
    citations: list[int]


class RecommendationOut(ApiModel):
    status: AnswerStatus
    steps: list[StepOut]
    citations: list[CitationOut]
    # True only for model-written steps (ANSWERED).
    ai_generated: bool
    provider: str | None
    model: str | None


@router.post("/tickets/{number}/recommendations", response_model=RecommendationOut)
async def recommend_resolution(
    number: TicketNumber,
    request: Request,
    tenant: Annotated[TenantContext, Depends(require(Permission.AI_REQUEST))],
    session: DbSession,
    embedder: EmbedderDep,
    llm: LlmDep,
) -> RecommendationOut:
    """Troubleshooting steps for the ticket from the knowledge base, each citing
    retrieved sources. NOT_FOUND: nothing relevant (no LLM call); NOT_SUPPORTED:
    the sources do not help. Synchronous; nothing is stored, the ticket is not
    changed, and no text is logged."""
    settings: Settings = request.app.state.settings
    started = time.perf_counter()
    ticket = await TicketRepository(session).get_by_number(tenant.organization_id, number)
    if ticket is None:
        raise NotFoundError("Ticket not found.", code="TICKET_NOT_FOUND")
    title, description, service = ticket.title, ticket.description, ticket.affected_service
    try:
        chunks = await retrieval.retrieve(
            session,
            embedder,
            tenant.organization_id,
            visible_visibilities(tenant.can(Permission.KNOWLEDGE_READ_ALL)),
            recommending.ticket_query(
                title=title, description=description, affected_service=service
            ),
            min_score=settings.ai_retrieval_min_score,
            request_id=tenant.request_id,
        )
    except LlmError as error:
        raise ai_failure(error, "ticket recommendations failed", tenant.request_id) from None
    # End the transaction before the slow model call; nothing below uses the database.
    await session.commit()
    try:
        result = await recommending.recommend(
            llm,
            title=title,
            description=description,
            affected_service=service,
            chunks=chunks,
            request_id=tenant.request_id,
        )
    except LlmError as error:
        raise ai_failure(error, "ticket recommendations failed", tenant.request_id) from None
    logger.info(
        "ticket recommendations completed",
        extra={
            "organizationId": str(tenant.organization_id),
            "ticketNumber": number,
            "status": result.status.value,
            "sources": len(chunks),
            "steps": len(result.steps),
            "citations": len(result.citations),
            "model": result.model,
            "durationMs": round((time.perf_counter() - started) * 1000),
            "requestId": tenant.request_id,
        },
    )
    return RecommendationOut(
        status=result.status,
        steps=[StepOut(text=s.text, citations=list(s.citations)) for s in result.steps],
        citations=[CitationOut.of(c) for c in result.citations],
        ai_generated=result.ai_generated,
        provider=result.provider,
        model=result.model,
    )
