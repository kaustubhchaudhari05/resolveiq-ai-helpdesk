"""How events travel between processes. The API and the worker publish; each API
process listens and hands events to its connection hub."""

import logging
from collections.abc import Callable
from typing import Protocol

from app.modules.realtime.events import Event

logger = logging.getLogger("app.realtime")

EventHandler = Callable[[Event], None]


class EventPublisher(Protocol):
    async def publish(self, event: Event) -> None:
        """Best effort: a failure is logged, never raised (realtime is optional)."""
        ...


class EventBus(EventPublisher, Protocol):
    async def start(self, handler: EventHandler) -> None:
        """Begin delivering every published event to `handler`."""
        ...

    async def close(self) -> None: ...


class InMemoryEventBus:
    """One process only (tests, and running without Redis). Keeps what was
    published in `published`."""

    def __init__(self) -> None:
        self.published: list[Event] = []
        self._handler: EventHandler | None = None

    async def publish(self, event: Event) -> None:
        self.published.append(event)
        if self._handler is not None:
            self._handler(event)

    async def start(self, handler: EventHandler) -> None:
        self._handler = handler

    async def close(self) -> None:
        self._handler = None
