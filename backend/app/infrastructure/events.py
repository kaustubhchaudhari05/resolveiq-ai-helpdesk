"""Redis pub/sub transport for realtime events (one channel per organization)."""

import asyncio
import contextlib
import logging
import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.modules.realtime.bus import EventHandler
from app.modules.realtime.events import Event

logger = logging.getLogger("app.realtime")

CHANNEL_PREFIX = "resolveiq:events:"
# Waits between reconnect attempts after the subscription fails.
RECONNECT_DELAYS = (1.0, 2.0, 5.0, 10.0, 30.0)


class RedisEventBus:
    """Publishes to `<prefix><organizationId>`; `start` subscribes to all of them.

    Delivery is best effort: an event published while a listener is
    reconnecting is lost, and clients reload whenever they reconnect.
    """

    def __init__(
        self, url: str, *, prefix: str = CHANNEL_PREFIX, timeout_seconds: float = 3.0
    ) -> None:
        self.prefix = prefix
        self._publisher: Redis = Redis.from_url(
            url, socket_connect_timeout=timeout_seconds, socket_timeout=timeout_seconds
        )
        # The listener waits for messages indefinitely: no read timeout.
        self._subscriber: Redis = Redis.from_url(
            url, socket_connect_timeout=timeout_seconds, health_check_interval=30
        )
        self._task: asyncio.Task[None] | None = None
        self.ready = asyncio.Event()

    def channel(self, organization_id: uuid.UUID) -> str:
        return f"{self.prefix}{organization_id}"

    async def publish(self, event: Event) -> None:
        try:
            await self._publisher.publish(self.channel(event.organization_id), event.to_json())
        except (RedisError, OSError) as error:
            logger.warning(
                "realtime publish failed",
                extra={"eventType": event.type.value, "errorType": type(error).__name__},
            )

    async def start(self, handler: EventHandler) -> None:
        self._task = asyncio.create_task(self._listen(handler), name="realtime-listener")

    async def _listen(self, handler: EventHandler) -> None:
        attempt = 0
        while True:
            pubsub = self._subscriber.pubsub(ignore_subscribe_messages=True)
            try:
                await pubsub.psubscribe(f"{self.prefix}*")
                self.ready.set()
                if attempt:
                    logger.info("realtime listener reconnected")
                attempt = 0
                async for message in pubsub.listen():
                    if message.get("type") == "pmessage":
                        _deliver(handler, message["data"])
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as error:
                self.ready.clear()
                delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
                attempt += 1
                logger.warning(
                    "realtime listener disconnected",
                    extra={"errorType": type(error).__name__, "retryInSeconds": delay},
                )
                await asyncio.sleep(delay)
            finally:
                with contextlib.suppress(RedisError, OSError):
                    await pubsub.aclose()

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self._subscriber.aclose()
        await self._publisher.aclose()


def _deliver(handler: EventHandler, data: bytes | str) -> None:
    try:
        event = Event.from_json(data)
    except (ValueError, KeyError, TypeError):
        logger.warning("realtime message ignored", extra={"reason": "malformed"})
        return
    try:
        handler(event)
    except Exception as error:  # one bad delivery must not stop the listener
        logger.error("realtime dispatch failed", extra={"errorType": type(error).__name__})
