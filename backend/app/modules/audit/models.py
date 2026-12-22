import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.database.columns import StrEnumText, uuid_primary_key


class AuditAction(StrEnum):
    TICKET_CREATED = "ticket.created"
    TICKET_UPDATED = "ticket.updated"
    TICKET_ASSIGNEE_CHANGED = "ticket.assignee_changed"
    TICKET_STATUS_CHANGED = "ticket.status_changed"
    # Fields changed by applying an AI analysis (instead of ticket.updated).
    TICKET_AI_SUGGESTION_APPLIED = "ticket.ai_suggestion_applied"
    # Written by the scheduled SLA check (no actor).
    TICKET_SLA_BREACHED = "ticket.sla_breached"
    # Linked to, moved between or unlinked from incidents.
    TICKET_INCIDENT_CHANGED = "ticket.incident_changed"
    INCIDENT_CREATED = "incident.created"
    INCIDENT_UPDATED = "incident.updated"
    INCIDENT_STATUS_CHANGED = "incident.status_changed"
    ORGANIZATION_CREATED = "organization.created"
    ORGANIZATION_RENAMED = "organization.renamed"
    MEMBERSHIP_ADDED = "membership.added"
    MEMBERSHIP_ROLE_CHANGED = "membership.role_changed"
    MEMBERSHIP_REMOVED = "membership.removed"
    KNOWLEDGE_DOCUMENT_UPLOADED = "knowledge_document.uploaded"
    KNOWLEDGE_DOCUMENT_UPDATED = "knowledge_document.updated"
    KNOWLEDGE_DOCUMENT_DELETED = "knowledge_document.deleted"


class AuditTargetType(StrEnum):
    TICKET = "ticket"
    MEMBERSHIP = "membership"
    ORGANIZATION = "organization"
    KNOWLEDGE_DOCUMENT = "knowledge_document"
    INCIDENT = "incident"


def _values(enum_type: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_type)


class AuditEvent(Base):
    """Who changed what, when. Insert-only: a database trigger rejects UPDATE.

    `changes` never holds ticket text (title, description, affected service):
    only that such a field changed. Knowledge documents: metadata only, never
    their text.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(f"action IN ({_values(AuditAction)})", name="action_valid"),
        CheckConstraint(f"target_type IN ({_values(AuditTargetType)})", name="target_type_valid"),
        Index("ix_audit_events_organization_id_created_at", "organization_id", "created_at"),
        Index(
            "ix_audit_events_organization_id_target",
            "organization_id",
            "target_type",
            "target_id",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_primary_key()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    # None for events of the system itself (the scheduled SLA check).
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    action: Mapped[AuditAction] = mapped_column(StrEnumText(AuditAction))
    target_type: Mapped[AuditTargetType] = mapped_column(StrEnumText(AuditTargetType))
    target_id: Mapped[uuid.UUID] = mapped_column()
    changes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    request_id: Mapped[str | None] = mapped_column(Text)
    # clock_timestamp(), not now(): events of one transaction keep their order.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
