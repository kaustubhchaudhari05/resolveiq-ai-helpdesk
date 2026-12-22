"""Events for domain objects, and the lookups the worker needs to build them."""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.models import TicketAiAnalysis
from app.modules.ai.repository import AnalysisRepository
from app.modules.incidents.models import Incident
from app.modules.knowledge.models import DocumentVisibility, KnowledgeDocument
from app.modules.notifications.models import Notification
from app.modules.realtime import events
from app.modules.realtime.events import Event
from app.modules.tickets.models import Ticket


def ticket_changed(ticket: Ticket) -> Event:
    return events.ticket_changed(
        ticket.organization_id, ticket.number, ticket.requester_id, ticket.updated_at.isoformat()
    )


def ticket_commented(ticket: Ticket, *, is_internal: bool) -> Event:
    return events.ticket_commented(
        ticket.organization_id, ticket.number, ticket.requester_id, is_internal=is_internal
    )


def analysis_changed(ticket: Ticket, analysis: TicketAiAnalysis) -> Event:
    return events.ai_analysis_changed(ticket.organization_id, ticket.number, analysis.status.value)


def document_changed(
    document: KnowledgeDocument, *, deleted: bool = False, was_visible_to_everyone: bool = False
) -> Event:
    """Sent to everyone when the document is, or was until this change, visible
    to everyone, so employees also hear that it disappeared."""
    return events.knowledge_document_changed(
        document.organization_id,
        document.id,
        index_status=None if deleted else document.index_status.value,
        visible_to_everyone=was_visible_to_everyone
        or document.visibility is DocumentVisibility.EVERYONE,
    )


def incident_changed(incident: Incident) -> Event:
    return events.incident_changed(incident.organization_id, incident.number)


def notifications_created(notifications: Iterable[Notification]) -> list[Event]:
    return [events.notification_created(n.organization_id, n.user_id, n.id) for n in notifications]


async def analysis_event(session: AsyncSession, analysis_id: uuid.UUID) -> Event | None:
    """The event for an analysis's current state (None if it or its ticket is gone)."""
    repository = AnalysisRepository(session)
    analysis = await repository.get(analysis_id)
    if analysis is None:
        return None
    ticket = await repository.ticket_of(analysis)
    return None if ticket is None else analysis_changed(ticket, analysis)


async def indexing_event(session: AsyncSession, job_id: uuid.UUID) -> Event | None:
    """The event for the document that still holds indexing job `job_id`."""
    document = await session.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.index_job_id == job_id)
    )
    return None if document is None else document_changed(document)
