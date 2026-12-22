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
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import (
    StrEnumText,
    created_at_column,
    updated_at_column,
    uuid_primary_key,
)
from app.modules.tickets.enums import TicketCategory, TicketPriority, TicketStatus

TITLE_MAX_LENGTH = 200
TEXT_MAX_LENGTH = 10_000
AFFECTED_SERVICE_MAX_LENGTH = 200


def _values(enum_type: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_type)


class Ticket(Base):
    """A support request in one organization.

    `number` is the per-organization number people use (#1, #2, ...); the service
    assigns it while holding a lock on the organization row. Membership of the
    requester and assignee is a business rule checked in code.
    """

    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("organization_id", "number"),
        # Target of the composite foreign key from ticket_comments.
        UniqueConstraint("id", "organization_id"),
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint(
            f"char_length(btrim(title)) BETWEEN 1 AND {TITLE_MAX_LENGTH}", name="title_length"
        ),
        CheckConstraint(
            f"char_length(btrim(description)) BETWEEN 1 AND {TEXT_MAX_LENGTH}",
            name="description_length",
        ),
        CheckConstraint(
            f"affected_service IS NULL OR char_length(btrim(affected_service)) "
            f"BETWEEN 1 AND {AFFECTED_SERVICE_MAX_LENGTH}",
            name="affected_service_length",
        ),
        CheckConstraint(
            f"category IS NULL OR category IN ({_values(TicketCategory)})", name="category_valid"
        ),
        CheckConstraint(f"priority IN ({_values(TicketPriority)})", name="priority_valid"),
        CheckConstraint(f"status IN ({_values(TicketStatus)})", name="status_valid"),
        Index("ix_tickets_organization_id_status", "organization_id", "status"),
        Index("ix_tickets_organization_id_assignee_id", "organization_id", "assignee_id"),
        Index("ix_tickets_organization_id_requester_id", "organization_id", "requester_id"),
        Index(
            "ix_tickets_organization_id_resolution_due_at", "organization_id", "resolution_due_at"
        ),
        # The incident must be in the ticket's organization. Incidents are never
        # deleted on their own (only with their organization, like tickets).
        ForeignKeyConstraint(
            ["incident_id", "organization_id"],
            ["incidents.id", "incidents.organization_id"],
            name="fk_tickets_incident_id_incidents",
        ),
        Index("ix_tickets_organization_id_incident_id", "organization_id", "incident_id"),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    number: Mapped[int] = mapped_column(Integer)
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[TicketCategory | None] = mapped_column(StrEnumText(TicketCategory))
    affected_service: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[TicketPriority] = mapped_column(
        StrEnumText(TicketPriority),
        default=TicketPriority.MEDIUM,
        server_default=text(f"'{TicketPriority.MEDIUM.value}'"),
    )
    status: Mapped[TicketStatus] = mapped_column(
        StrEnumText(TicketStatus),
        default=TicketStatus.OPEN,
        server_default=text(f"'{TicketStatus.OPEN.value}'"),
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SLA (see app/modules/tickets/sla.py). The breach marks are set by the
    # scheduled check; `sla_paused_at` is set while WAITING_FOR_EMPLOYEE.
    first_response_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolution_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_breached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_breached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The incident this ticket is part of (at most one).
    incident_id: Mapped[uuid.UUID | None] = mapped_column()


class TicketComment(Base):
    """A comment on a ticket. Internal comments are visible only to support staff.

    The composite foreign key (ticket_id, organization_id) makes the database reject
    a comment whose organization differs from its ticket's.
    """

    __tablename__ = "ticket_comments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ticket_id", "organization_id"],
            ["tickets.id", "tickets.organization_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"char_length(btrim(body)) BETWEEN 1 AND {TEXT_MAX_LENGTH}", name="body_length"
        ),
        Index("ix_ticket_comments_ticket_id_created_at", "ticket_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column()
    ticket_id: Mapped[uuid.UUID] = mapped_column()
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    body: Mapped[str] = mapped_column(Text)
    is_internal: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = created_at_column()
