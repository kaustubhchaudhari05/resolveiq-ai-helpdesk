"""AI ticket analysis use cases.

Requests (API side) create a PENDING row; the worker runs `run_analysis`, which
moves it PENDING → RUNNING → SUCCEEDED/FAILED. The LLM call happens between two
short transactions, never inside one. Ticket fields are never changed here.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, NotFoundError
from app.infrastructure.database import Database
from app.infrastructure.llm import LlmClient, LlmError, StructuredRequest, StructuredResult
from app.modules.ai.analysis import TicketAnalysisOutput, analysis_request
from app.modules.ai.models import AnalysisErrorCode, AnalysisStatus, TicketAiAnalysis
from app.modules.ai.repository import AnalysisRepository
from app.modules.audit.models import AuditAction
from app.modules.audit.queries import ticket_text_edited_since
from app.modules.tickets import service as tickets
from app.modules.tickets.enums import TicketStatus
from app.modules.tickets.models import Ticket
from app.modules.tickets.repository import TicketRepository
from app.modules.users.repository import UserDirectory, UserRepository

logger = logging.getLogger("app.ai")

# A PENDING or RUNNING analysis older than this is treated as lost (worker stopped
# or crashed) and may be replaced by a new request.
STALE_AFTER = timedelta(minutes=15)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class AnalysisView:
    analysis: TicketAiAnalysis
    users: UserDirectory
    # The ticket text the model read (title, description, affected service) was
    # edited afterwards.
    ticket_changed: bool


async def _ticket(session: AsyncSession, organization_id: uuid.UUID, number: int) -> Ticket:
    ticket = await TicketRepository(session).get_by_number(organization_id, number)
    if ticket is None:
        raise NotFoundError("Ticket not found.", code="TICKET_NOT_FOUND")
    return ticket


async def _view(session: AsyncSession, ticket: Ticket, analysis: TicketAiAnalysis) -> AnalysisView:
    users = await UserRepository(session).directory([analysis.requested_by_id])
    # The text the model read was edited afterwards (status changes and applied
    # suggestions do not make the analysis stale).
    changed = analysis.started_at is not None and await ticket_text_edited_since(
        session, ticket.organization_id, ticket.id, analysis.started_at
    )
    return AnalysisView(analysis, users, changed)


def create_pending(
    session: AsyncSession, ticket: Ticket, *, requested_by_id: uuid.UUID | None
) -> TicketAiAnalysis:
    """Add a PENDING analysis to the session (flushed with the caller's transaction)."""
    analysis = TicketAiAnalysis(
        id=uuid.uuid4(),
        organization_id=ticket.organization_id,
        ticket_id=ticket.id,
        status=AnalysisStatus.PENDING,
        requested_by_id=requested_by_id,
    )
    session.add(analysis)
    return analysis


async def latest_analysis(
    session: AsyncSession, organization_id: uuid.UUID, number: int
) -> AnalysisView:
    ticket = await _ticket(session, organization_id, number)
    analysis = await AnalysisRepository(session).latest(ticket.id)
    if analysis is None:
        raise NotFoundError("This ticket has no AI analysis.", code="AI_ANALYSIS_NOT_FOUND")
    return await _view(session, ticket, analysis)


async def request_analysis(
    session: AsyncSession,
    organization_id: uuid.UUID,
    number: int,
    *,
    requested_by_id: uuid.UUID,
    now: datetime | None = None,
) -> AnalysisView:
    """A new PENDING analysis. The ticket row lock serialises concurrent requests."""
    now = now or _now()
    ticket = await TicketRepository(session).get_by_number(organization_id, number, for_update=True)
    if ticket is None:
        raise NotFoundError("Ticket not found.", code="TICKET_NOT_FOUND")
    if ticket.status is TicketStatus.CLOSED:
        raise ConflictError("TICKET_CLOSED", "This ticket is closed.")
    repository = AnalysisRepository(session)
    active = await repository.active(ticket.id)
    if active is not None:
        if (active.started_at or active.created_at) > now - STALE_AFTER:
            raise ConflictError(
                "AI_ANALYSIS_IN_PROGRESS", "An AI analysis of this ticket is already in progress."
            )
        _fail(active, AnalysisErrorCode.ABANDONED, now)
        logger.warning(
            "ai analysis abandoned",
            extra={"analysisId": str(active.id), "organizationId": str(organization_id)},
        )
        await session.flush()
    analysis = create_pending(session, ticket, requested_by_id=requested_by_id)
    await session.flush()
    await session.refresh(analysis)
    return await _view(session, ticket, analysis)


async def mark_not_queued(
    session: AsyncSession, analysis_id: uuid.UUID, *, now: datetime | None = None
) -> None:
    analysis = await AnalysisRepository(session).get(analysis_id, for_update=True)
    if analysis is not None and analysis.status is AnalysisStatus.PENDING:
        _fail(analysis, AnalysisErrorCode.QUEUE_UNAVAILABLE, now or _now())


def _fail(analysis: TicketAiAnalysis, code: str, now: datetime) -> None:
    analysis.status = AnalysisStatus.FAILED
    analysis.error_code = code
    analysis.completed_at = now


# --- applying suggestions ---------------------------------------------------------


class SuggestionField(StrEnum):
    """Suggestions staff may copy onto the ticket (attribute names on both rows)."""

    CATEGORY = "category"
    AFFECTED_SERVICE = "affected_service"
    PRIORITY = "priority"


_API_NAMES = {
    SuggestionField.CATEGORY: "category",
    SuggestionField.AFFECTED_SERVICE: "affectedService",
    SuggestionField.PRIORITY: "priority",
}


async def apply_suggestions(
    session: AsyncSession,
    viewer: tickets.Viewer,
    number: int,
    analysis_id: uuid.UUID,
    fields: frozenset[SuggestionField],
) -> tickets.TicketView:
    """Copy the chosen suggestions of the ticket's newest successful analysis onto
    the ticket, through the normal ticket update (same lock, checks and audit, but
    recorded as ticket.ai_suggestion_applied). Unchanged fields are skipped; if
    nothing changes, no event is written."""
    ticket = await TicketRepository(session).get_by_number(
        viewer.organization_id, number, for_update=True
    )
    if ticket is None:
        raise NotFoundError("Ticket not found.", code="TICKET_NOT_FOUND")
    repository = AnalysisRepository(session)
    analysis = await repository.get(analysis_id)
    if analysis is None or analysis.ticket_id != ticket.id:
        raise NotFoundError("This ticket has no such AI analysis.", code="AI_ANALYSIS_NOT_FOUND")
    if analysis.status is not AnalysisStatus.SUCCEEDED:
        raise ConflictError("AI_ANALYSIS_NOT_READY", "This AI analysis has no suggestions.")
    latest = await repository.latest(ticket.id)
    if latest is None or latest.id != analysis.id:
        raise ConflictError("AI_ANALYSIS_OUTDATED", "A newer AI analysis of this ticket exists.")
    if ticket.status is TicketStatus.CLOSED:
        raise ConflictError("TICKET_CLOSED", "This ticket is closed.")
    empty = [f for f in SuggestionField if f in fields and getattr(analysis, f.value) is None]
    if empty:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "The request is invalid.",
            {
                "fields": [
                    {"field": "fields", "message": f"No suggestion for {_API_NAMES[f]}."}
                    for f in empty
                ]
            },
        )
    differing = frozenset(
        f.value for f in fields if getattr(analysis, f.value) != getattr(ticket, f.value)
    )
    if not differing:
        return await tickets.get_ticket(session, viewer, number)
    changes = tickets.TicketChanges(
        fields=differing,
        category=analysis.category,
        affected_service=analysis.affected_service,
        priority=analysis.priority,
    )
    return await tickets.update_ticket(
        session,
        viewer,
        number,
        changes,
        fields_action=AuditAction.TICKET_AI_SUGGESTION_APPLIED,
        audit_details={"analysisId": str(analysis.id)},
    )


# --- worker --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Outcome:
    result: StructuredResult[TicketAnalysisOutput] | None = None
    error_code: str | None = None


async def run_analysis(
    database: Database,
    llm: LlmClient,
    analysis_id: uuid.UUID,
    *,
    request_id: str | None = None,
) -> AnalysisStatus | None:
    """Run one queued analysis. Safe to call more than once: only a PENDING
    analysis is started, and only a RUNNING one receives the result. Returns the
    final status, or None when there was nothing to do."""
    async with database.session() as session:
        analysis = await AnalysisRepository(session).get(analysis_id, for_update=True)
        if analysis is None or analysis.status is not AnalysisStatus.PENDING:
            _log(analysis_id, None, "skipped", request_id=request_id)
            return None
        organization_id = analysis.organization_id
        ticket = await AnalysisRepository(session).ticket_of(analysis)
        if ticket is None or ticket.status is TicketStatus.CLOSED:
            _fail(analysis, AnalysisErrorCode.TICKET_CLOSED, _now())
            _log(
                analysis_id, organization_id, "failed", AnalysisErrorCode.TICKET_CLOSED, request_id
            )
            return AnalysisStatus.FAILED
        analysis.status = AnalysisStatus.RUNNING
        analysis.started_at = _now()
        analysis.ticket_updated_at = ticket.updated_at
        analysis.provider = llm.provider
        analysis.model = llm.model
        request = analysis_request(
            title=ticket.title,
            description=ticket.description,
            affected_service=ticket.affected_service,
            request_id=request_id,
        )

    outcome = await _call(llm, request, analysis_id)

    async with database.session() as session:
        analysis = await AnalysisRepository(session).get(analysis_id, for_update=True)
        if analysis is None or analysis.status is not AnalysisStatus.RUNNING:
            # Ticket deleted, or the analysis was replaced as abandoned meanwhile.
            _log(analysis_id, organization_id, "discarded", request_id=request_id)
            return None
        if outcome.result is None:
            code = outcome.error_code or AnalysisErrorCode.INTERNAL_ERROR
            _fail(analysis, code, _now())
            _log(analysis_id, organization_id, "failed", code, request_id)
            return AnalysisStatus.FAILED
        _succeed(analysis, outcome.result)
        _log(analysis_id, organization_id, "succeeded", request_id=request_id)
        return AnalysisStatus.SUCCEEDED


async def _call(
    llm: LlmClient,
    request: StructuredRequest[TicketAnalysisOutput],
    analysis_id: uuid.UUID,
) -> _Outcome:
    try:
        return _Outcome(result=await llm.generate_structured(request))
    except LlmError as error:
        return _Outcome(error_code=error.code.value)
    except Exception as error:
        # A bug, not a provider failure: record it, never the message.
        logger.error(
            "ai analysis crashed",
            extra={"analysisId": str(analysis_id), "errorType": type(error).__name__},
        )
        return _Outcome(error_code=AnalysisErrorCode.INTERNAL_ERROR)


def _succeed(analysis: TicketAiAnalysis, result: StructuredResult[TicketAnalysisOutput]) -> None:
    value = result.value
    analysis.status = AnalysisStatus.SUCCEEDED
    analysis.category = value.category
    analysis.affected_service = value.affected_service or None
    analysis.priority = value.priority
    analysis.priority_reason = value.priority_reason
    analysis.summary = value.summary
    analysis.duration_ms = result.duration_ms
    analysis.input_tokens = result.input_tokens
    analysis.output_tokens = result.output_tokens
    analysis.completed_at = _now()


def _log(
    analysis_id: uuid.UUID,
    organization_id: uuid.UUID | None,
    outcome: str,
    error_code: str | None = None,
    request_id: str | None = None,
) -> None:
    logger.log(
        logging.WARNING if outcome == "failed" else logging.INFO,
        "ai analysis finished",
        extra={
            "analysisId": str(analysis_id),
            "organizationId": None if organization_id is None else str(organization_id),
            "outcome": outcome,
            "errorCode": error_code,
            "requestId": request_id,
        },
    )
