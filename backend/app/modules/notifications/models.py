import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import StrEnumText, uuid_primary_key


class NotificationKind(StrEnum):
    TICKET_ASSIGNED = "ticket.assigned"
    TICKET_STATUS_CHANGED = "ticket.status_changed"
    TICKET_COMMENTED = "ticket.commented"
    # From the scheduled SLA check; data `{"deadline": "response"|"resolution"}`.
    TICKET_SLA_BREACHED = "ticket.sla_breached"


def _values(enum_type: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_type)


class Notification(Base):
    """Something happened on a ticket that `user_id` should know about.

    `data` holds ids and statuses only (e.g. `{"from": "OPEN", "to": "RESOLVED"}`,
    `{"isInternal": true}`), never ticket or comment text. The composite foreign
    key keeps a notification in its ticket's organization; it goes with the ticket.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ticket_id", "organization_id"],
            ["tickets.id", "tickets.organization_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(f"kind IN ({_values(NotificationKind)})", name="kind_valid"),
        CheckConstraint("jsonb_typeof(data) = 'object'", name="data_is_object"),
        Index(
            "ix_notifications_user_id_organization_id_created_at",
            "user_id",
            "organization_id",
            "created_at",
        ),
        Index(
            "ix_notifications_unread",
            "user_id",
            "organization_id",
            postgresql_where=text("read_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column()
    ticket_id: Mapped[uuid.UUID] = mapped_column()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # Who did it (None for the system, or once that user is deleted).
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[NotificationKind] = mapped_column(StrEnumText(NotificationKind))
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # clock_timestamp(): notifications of one change keep their order.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
