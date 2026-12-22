import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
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
from app.modules.incidents.enums import IncidentSeverity, IncidentStatus

TITLE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 10_000
AFFECTED_SERVICE_MAX_LENGTH = 200


def _values(enum_type: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_type)


class Incident(Base):
    """A service disruption in one organization that groups related tickets
    (tickets.incident_id). Managed by support staff; `number` is per
    organization (INC-1, INC-2, ...) and assigned under the organization row lock.
    """

    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("organization_id", "number"),
        # Target of the composite foreign key from tickets.
        UniqueConstraint("id", "organization_id"),
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint(
            f"char_length(btrim(title)) BETWEEN 1 AND {TITLE_MAX_LENGTH}", name="title_length"
        ),
        CheckConstraint(
            f"char_length(btrim(description)) BETWEEN 1 AND {DESCRIPTION_MAX_LENGTH}",
            name="description_length",
        ),
        CheckConstraint(
            f"affected_service IS NULL OR char_length(btrim(affected_service)) "
            f"BETWEEN 1 AND {AFFECTED_SERVICE_MAX_LENGTH}",
            name="affected_service_length",
        ),
        CheckConstraint(f"severity IN ({_values(IncidentSeverity)})", name="severity_valid"),
        CheckConstraint(f"status IN ({_values(IncidentStatus)})", name="status_valid"),
        CheckConstraint(
            "(status = 'RESOLVED') = (resolved_at IS NOT NULL)", name="resolved_at_matches"
        ),
        Index("ix_incidents_organization_id_status", "organization_id", "status"),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    # Staff only; never written to the audit log.
    description: Mapped[str] = mapped_column(Text)
    affected_service: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[IncidentSeverity] = mapped_column(StrEnumText(IncidentSeverity))
    status: Mapped[IncidentStatus] = mapped_column(
        StrEnumText(IncidentStatus),
        default=IncidentStatus.INVESTIGATING,
        server_default=text(f"'{IncidentStatus.INVESTIGATING.value}'"),
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
