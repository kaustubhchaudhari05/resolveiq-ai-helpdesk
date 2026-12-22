"""The WebSocket connections of one API process, grouped by organization."""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from enum import Enum

from app.modules.realtime.events import Event, EventType

logger = logging.getLogger("app.realtime")

MAX_CONNECTIONS_PER_USER = 5
# Messages waiting for one slow client; beyond this the connection is closed
# (the client reconnects and reloads, which is cheaper than an endless backlog).
MAX_QUEUED_MESSAGES = 100


class Signal(Enum):
    """Instructions for a connection's loop, queued between its messages."""

    RECHECK_MEMBERSHIP = "recheck"
    OVERLOADED = "overloaded"


QueueItem = str | Signal


@dataclass(eq=False)
class Connection:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    is_staff: bool
    queue: asyncio.Queue[QueueItem] = field(
        default_factory=lambda: asyncio.Queue(maxsize=MAX_QUEUED_MESSAGES + 1)
    )
    _overloaded: bool = False

    def offer(self, item: QueueItem) -> None:
        if self._overloaded:
            return
        if self.queue.qsize() >= MAX_QUEUED_MESSAGES:
            # The last free slot is kept for this signal.
            self._overloaded = True
            self.queue.put_nowait(Signal.OVERLOADED)
            return
        self.queue.put_nowait(item)


class ConnectionHub:
    def __init__(self, *, max_per_user: int = MAX_CONNECTIONS_PER_USER) -> None:
        self.max_per_user = max_per_user
        self._by_organization: dict[uuid.UUID, set[Connection]] = {}
        self._per_user: dict[uuid.UUID, int] = {}

    def register(self, connection: Connection) -> bool:
        """False when the user already has the maximum number of connections
        (counted per API process)."""
        count = self._per_user.get(connection.user_id, 0)
        if count >= self.max_per_user:
            return False
        self._per_user[connection.user_id] = count + 1
        self._by_organization.setdefault(connection.organization_id, set()).add(connection)
        return True

    def unregister(self, connection: Connection) -> None:
        connections = self._by_organization.get(connection.organization_id)
        if connections is None or connection not in connections:
            return
        connections.discard(connection)
        if not connections:
            del self._by_organization[connection.organization_id]
        remaining = self._per_user[connection.user_id] - 1
        if remaining:
            self._per_user[connection.user_id] = remaining
        else:
            del self._per_user[connection.user_id]

    def connection_count(self) -> int:
        return sum(len(c) for c in self._by_organization.values())

    def dispatch(self, event: Event) -> None:
        """Queue `event` for every connection of its organization whose user is in
        the audience. Never raises."""
        connections = self._by_organization.get(event.organization_id, ())
        delivered = 0
        for connection in list(connections):
            if not event.audience.includes(connection.user_id, is_staff=connection.is_staff):
                continue
            if event.type is EventType.MEMBERSHIP_CHANGED:
                connection.offer(Signal.RECHECK_MEMBERSHIP)
            connection.offer(event.client_message())
            delivered += 1
        logger.debug(
            "realtime event dispatched",
            extra={
                "eventType": event.type.value,
                "organizationId": str(event.organization_id),
                "connections": delivered,
            },
        )
