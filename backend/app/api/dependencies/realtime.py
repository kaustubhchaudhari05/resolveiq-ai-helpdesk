from typing import Annotated, cast

from fastapi import BackgroundTasks, Depends, Request

from app.modules.realtime.bus import EventPublisher
from app.modules.realtime.events import Event


class Events:
    """Publishes realtime events after the response, i.e. after the request's
    transaction has committed (a failed request publishes nothing)."""

    def __init__(self, publisher: EventPublisher, background: BackgroundTasks) -> None:
        self._publisher = publisher
        self._background = background

    def publish(self, *events: Event) -> None:
        for event in events:
            self._background.add_task(self._publisher.publish, event)

    async def publish_now(self, event: Event) -> None:
        """For changes already committed by the route itself (also when it then
        returns an error, which skips background tasks)."""
        await self._publisher.publish(event)


def get_events(request: Request, background: BackgroundTasks) -> Events:
    return Events(cast(EventPublisher, request.app.state.events), background)


EventsDep = Annotated[Events, Depends(get_events)]
