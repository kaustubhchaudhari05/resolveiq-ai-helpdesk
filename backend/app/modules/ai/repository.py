import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.models import ACTIVE_STATUSES, TicketAiAnalysis
from app.modules.tickets.models import Ticket


class AnalysisRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self, analysis_id: uuid.UUID, *, for_update: bool = False
    ) -> TicketAiAnalysis | None:
        query = select(TicketAiAnalysis).where(TicketAiAnalysis.id == analysis_id)
        if for_update:
            query = query.with_for_update()
        return await self._session.scalar(query)

    async def latest(self, ticket_id: uuid.UUID) -> TicketAiAnalysis | None:
        return await self._session.scalar(
            select(TicketAiAnalysis)
            .where(TicketAiAnalysis.ticket_id == ticket_id)
            .order_by(TicketAiAnalysis.created_at.desc(), TicketAiAnalysis.id.desc())
            .limit(1)
        )

    async def active(self, ticket_id: uuid.UUID) -> TicketAiAnalysis | None:
        """The PENDING or RUNNING analysis of a ticket (at most one exists)."""
        return await self._session.scalar(
            select(TicketAiAnalysis)
            .where(
                TicketAiAnalysis.ticket_id == ticket_id,
                TicketAiAnalysis.status.in_(ACTIVE_STATUSES),
            )
            .with_for_update()
        )

    async def ticket_of(self, analysis: TicketAiAnalysis) -> Ticket | None:
        """The analysed ticket, looked up by id *and* organization."""
        return await self._session.scalar(
            select(Ticket).where(
                Ticket.id == analysis.ticket_id,
                Ticket.organization_id == analysis.organization_id,
            )
        )
