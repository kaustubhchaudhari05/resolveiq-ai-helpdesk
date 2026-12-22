"""Who is notified about a ticket change (pure).

Nobody is told about their own action. Visibility (still a member, allowed to
see the ticket or internal notes) is checked by the service against the
database.
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from app.modules.notifications.models import NotificationKind
from app.modules.tickets.enums import TicketStatus


@dataclass(frozen=True)
class Planned:
    user_id: uuid.UUID
    kind: NotificationKind
    data: dict[str, Any] = field(default_factory=dict)


def for_assignment(
    actor_id: uuid.UUID, before: uuid.UUID | None, after: uuid.UUID | None
) -> list[Planned]:
    """The new assignee, unless they assigned themselves."""
    if after is None or after == before or after == actor_id:
        return []
    return [Planned(after, NotificationKind.TICKET_ASSIGNED)]


def for_status(
    actor_id: uuid.UUID,
    *,
    actor_is_staff: bool,
    requester_id: uuid.UUID,
    assignee_id: uuid.UUID | None,
    before: TicketStatus,
    after: TicketStatus,
) -> list[Planned]:
    """Staff moved it: the requester. The requester moved it: the assignee."""
    if before is after:
        return []
    recipient = requester_id if actor_is_staff else assignee_id
    if recipient is None or recipient == actor_id:
        return []
    data = {"from": before.value, "to": after.value}
    return [Planned(recipient, NotificationKind.TICKET_STATUS_CHANGED, data)]


def for_comment(
    actor_id: uuid.UUID,
    *,
    requester_id: uuid.UUID,
    assignee_id: uuid.UUID | None,
    is_internal: bool,
) -> list[Planned]:
    """Public comments: requester and assignee. Internal notes: the assignee."""
    candidates = [assignee_id] if is_internal else [requester_id, assignee_id]
    recipients: list[uuid.UUID] = []
    for user_id in candidates:
        if user_id is not None and user_id != actor_id and user_id not in recipients:
            recipients.append(user_id)
    data = {"isInternal": is_internal}
    return [Planned(u, NotificationKind.TICKET_COMMENTED, data) for u in recipients]
