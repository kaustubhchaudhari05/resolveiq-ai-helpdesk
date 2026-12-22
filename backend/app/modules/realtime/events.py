"""Realtime events (pure).

An event names what changed by id only; clients reload the data over REST, so
every permission rule stays in the REST endpoints. Each event still carries an
audience, and a connection receives it only if its user belongs to it.
"""

import json
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EventType(StrEnum):
    TICKET_CHANGED = "ticket.changed"
    TICKET_COMMENTED = "ticket.commented"
    AI_ANALYSIS_CHANGED = "ai_analysis.changed"
    KNOWLEDGE_DOCUMENT_CHANGED = "knowledge_document.changed"
    # The listed users' memberships changed: their connections re-read it.
    MEMBERSHIP_CHANGED = "membership.changed"
    # A notification for one user (the header bell reloads).
    NOTIFICATION_CREATED = "notification.created"
    # An incident or its ticket list changed (staff only).
    INCIDENT_CHANGED = "incident.changed"


@dataclass(frozen=True)
class Audience:
    """Who may receive an event within its organization."""

    staff: bool = False
    everyone: bool = False
    user_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    def includes(self, user_id: uuid.UUID, *, is_staff: bool) -> bool:
        return self.everyone or (self.staff and is_staff) or user_id in self.user_ids


@dataclass(frozen=True)
class Event:
    type: EventType
    organization_id: uuid.UUID
    audience: Audience
    # Ids and small status values only: never ticket, comment or document text.
    payload: dict[str, str | int | bool | None] = field(default_factory=dict)

    def client_message(self) -> str:
        """The JSON sent to a browser: the type and the payload, no audience."""
        return json.dumps({"type": self.type.value, **self.payload})

    def to_json(self) -> str:
        """Wire format between processes (Redis)."""
        return json.dumps(
            {
                "type": self.type.value,
                "organizationId": str(self.organization_id),
                "payload": self.payload,
                "audience": {
                    "staff": self.audience.staff,
                    "everyone": self.audience.everyone,
                    "userIds": sorted(str(u) for u in self.audience.user_ids),
                },
            }
        )

    @classmethod
    def from_json(cls, raw: str | bytes) -> "Event":
        """Raises ValueError (or KeyError/TypeError) for anything malformed."""
        data: Any = json.loads(raw)
        audience = data["audience"]
        payload = data["payload"]
        if not isinstance(payload, dict) or not all(
            value is None or isinstance(value, str | int | bool) for value in payload.values()
        ):
            raise ValueError("invalid payload")
        return cls(
            type=EventType(data["type"]),
            organization_id=uuid.UUID(data["organizationId"]),
            audience=Audience(
                staff=bool(audience["staff"]),
                everyone=bool(audience["everyone"]),
                user_ids=frozenset(uuid.UUID(u) for u in audience["userIds"]),
            ),
            payload={str(key): value for key, value in payload.items()},
        )


# --- builders --------------------------------------------------------------------------


def ticket_changed(
    organization_id: uuid.UUID, number: int, requester_id: uuid.UUID, updated_at: str
) -> Event:
    return Event(
        EventType.TICKET_CHANGED,
        organization_id,
        Audience(staff=True, user_ids=frozenset({requester_id})),
        {"ticketNumber": number, "updatedAt": updated_at},
    )


def ticket_commented(
    organization_id: uuid.UUID, number: int, requester_id: uuid.UUID, *, is_internal: bool
) -> Event:
    # Internal notes are staff only, like the comments endpoint.
    users = frozenset() if is_internal else frozenset({requester_id})
    return Event(
        EventType.TICKET_COMMENTED,
        organization_id,
        Audience(staff=True, user_ids=users),
        {"ticketNumber": number, "isInternal": is_internal},
    )


def ai_analysis_changed(organization_id: uuid.UUID, number: int, status: str) -> Event:
    return Event(
        EventType.AI_ANALYSIS_CHANGED,
        organization_id,
        Audience(staff=True),
        {"ticketNumber": number, "status": status},
    )


def knowledge_document_changed(
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    index_status: str | None,
    visible_to_everyone: bool,
) -> Event:
    """`index_status` None: the document was deleted. A visibility change is sent
    to everyone (employees may have to drop or show the document)."""
    return Event(
        EventType.KNOWLEDGE_DOCUMENT_CHANGED,
        organization_id,
        Audience(staff=True, everyone=visible_to_everyone),
        {"documentId": str(document_id), "indexStatus": index_status},
    )


def membership_changed(organization_id: uuid.UUID, user_id: uuid.UUID) -> Event:
    return Event(
        EventType.MEMBERSHIP_CHANGED,
        organization_id,
        Audience(user_ids=frozenset({user_id})),
    )


def notification_created(
    organization_id: uuid.UUID, user_id: uuid.UUID, notification_id: uuid.UUID
) -> Event:
    return Event(
        EventType.NOTIFICATION_CREATED,
        organization_id,
        Audience(user_ids=frozenset({user_id})),
        {"notificationId": str(notification_id)},
    )


def incident_changed(organization_id: uuid.UUID, number: int) -> Event:
    return Event(
        EventType.INCIDENT_CHANGED,
        organization_id,
        Audience(staff=True),
        {"incidentNumber": number},
    )
