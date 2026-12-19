import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import StrEnumText, uuid_primary_key
from app.modules.tickets.enums import TicketCategory, TicketPriority
from app.modules.tickets.models import AFFECTED_SERVICE_MAX_LENGTH

PRIORITY_REASON_MAX_LENGTH = 500
SUMMARY_MAX_LENGTH = 1000
ERROR_CODE_MAX_LENGTH = 64


class AnalysisStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


ACTIVE_STATUSES = (AnalysisStatus.PENDING, AnalysisStatus.RUNNING)


class AnalysisErrorCode(StrEnum):
    """Why an analysis failed when the LLM itself did not (its errors are stored as
    their LlmErrorCode value)."""

    QUEUE_UNAVAILABLE = "AI_QUEUE_UNAVAILABLE"
    # Pending or running for too long (worker stopped or crashed); replaced.
    ABANDONED = "AI_ANALYSIS_ABANDONED"
    TICKET_CLOSED = "TICKET_CLOSED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


def _values(enum_type: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_type)


def _text_length(column: str, maximum: int) -> str:
    return f"{column} IS NULL OR char_length(btrim({column})) BETWEEN 1 AND {maximum}"


_ACTIVE = ", ".join(f"'{status.value}'" for status in ACTIVE_STATUSES)


class TicketAiAnalysis(Base):
    """One AI analysis of a ticket: suggestions for staff, never ticket fields.

    Rows are kept as history; the newest is the current one. At most one analysis
    per ticket may be PENDING or RUNNING (partial unique index). The composite
    foreign key keeps the analysis in its ticket's organization.
    """

    __tablename__ = "ticket_ai_analyses"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ticket_id", "organization_id"],
            ["tickets.id", "tickets.organization_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(f"status IN ({_values(AnalysisStatus)})", name="status_valid"),
        CheckConstraint(
            f"category IS NULL OR category IN ({_values(TicketCategory)})", name="category_valid"
        ),
        CheckConstraint(
            f"priority IS NULL OR priority IN ({_values(TicketPriority)})", name="priority_valid"
        ),
        CheckConstraint(
            _text_length("affected_service", AFFECTED_SERVICE_MAX_LENGTH),
            name="affected_service_length",
        ),
        CheckConstraint(
            _text_length("priority_reason", PRIORITY_REASON_MAX_LENGTH),
            name="priority_reason_length",
        ),
        CheckConstraint(_text_length("summary", SUMMARY_MAX_LENGTH), name="summary_length"),
        CheckConstraint(
            _text_length("error_code", ERROR_CODE_MAX_LENGTH), name="error_code_length"
        ),
        CheckConstraint(
            "status <> 'SUCCEEDED' OR (category IS NOT NULL AND priority IS NOT NULL "
            "AND priority_reason IS NOT NULL AND summary IS NOT NULL)",
            name="succeeded_has_result",
        ),
        CheckConstraint("status <> 'FAILED' OR error_code IS NOT NULL", name="failed_has_code"),
        Index("ix_ticket_ai_analyses_ticket_id_created_at", "ticket_id", "created_at"),
        Index(
            "uq_ticket_ai_analyses_active_ticket",
            "ticket_id",
            unique=True,
            postgresql_where=text(f"status IN ({_ACTIVE})"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column()
    ticket_id: Mapped[uuid.UUID] = mapped_column()
    status: Mapped[AnalysisStatus] = mapped_column(StrEnumText(AnalysisStatus))
    # None: started automatically when the ticket was created.
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    category: Mapped[TicketCategory | None] = mapped_column(StrEnumText(TicketCategory))
    affected_service: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[TicketPriority | None] = mapped_column(StrEnumText(TicketPriority))
    priority_reason: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    # The ticket's updated_at when it was read for the analysis.
    ticket_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # clock_timestamp(): rows created in one transaction still sort by creation.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
