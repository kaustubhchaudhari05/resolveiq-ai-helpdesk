"""Writing audit events. Call inside the transaction of the change itself, so a
change is never committed without its event (and vice versa)."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditAction, AuditEvent, AuditTargetType


@dataclass(frozen=True)
class AuditContext:
    """Who is acting (None: the system), and the request to link the event to
    in the logs."""

    actor_id: uuid.UUID | None
    request_id: str | None = None


def change(before: object, after: object) -> dict[str, Any]:
    return {"from": _json(before), "to": _json(after)}


def _json(value: object) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)  # UUIDs and StrEnums


def record(
    session: AsyncSession,
    audit: AuditContext,
    *,
    organization_id: uuid.UUID,
    action: AuditAction,
    target_type: AuditTargetType,
    target_id: uuid.UUID,
    changes: dict[str, Any],
) -> AuditEvent:
    event = AuditEvent(
        organization_id=organization_id,
        actor_id=audit.actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        changes=changes,
        request_id=audit.request_id,
    )
    session.add(event)
    return event


SYSTEM = AuditContext(actor_id=None)
