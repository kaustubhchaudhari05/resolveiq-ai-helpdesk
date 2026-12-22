"""RedisEventBus against the test Redis (a unique channel prefix per test)."""

import asyncio
import logging
import uuid

import pytest
from redis.asyncio import Redis

from app.infrastructure.events import RedisEventBus
from app.modules.realtime import events
from app.modules.realtime.events import Event

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def new_bus(redis_url: str) -> RedisEventBus:
    return RedisEventBus(redis_url, prefix=f"resolveiq-test:{uuid.uuid4()}:")


async def receive(queue: "asyncio.Queue[Event]") -> Event:
    return await asyncio.wait_for(queue.get(), 5)


async def test_published_events_reach_the_listener(redis_url: str) -> None:
    bus = new_bus(redis_url)
    received: asyncio.Queue[Event] = asyncio.Queue()
    await bus.start(received.put_nowait)
    try:
        await asyncio.wait_for(bus.ready.wait(), 5)
        first = events.ticket_changed(uuid.uuid4(), 1, uuid.uuid4(), "2026-12-22T10:00:00+00:00")
        second = events.membership_changed(uuid.uuid4(), uuid.uuid4())

        await bus.publish(first)
        await bus.publish(second)

        assert await receive(received) == first
        assert await receive(received) == second
    finally:
        await bus.close()


async def test_malformed_messages_are_skipped(
    redis_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    bus = new_bus(redis_url)
    received: asyncio.Queue[Event] = asyncio.Queue()
    await bus.start(received.put_nowait)
    raw = Redis.from_url(redis_url)
    try:
        await asyncio.wait_for(bus.ready.wait(), 5)
        organization_id = uuid.uuid4()
        await raw.publish(bus.channel(organization_id), "not an event")
        event = events.ai_analysis_changed(organization_id, 3, "FAILED")
        await bus.publish(event)

        assert await receive(received) == event
        assert "realtime message ignored" in [r.getMessage() for r in caplog.records]
    finally:
        await raw.aclose()
        await bus.close()


async def test_publish_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    # Nothing listens on port 1: the connection is refused.
    bus = RedisEventBus("redis://127.0.0.1:1/0", timeout_seconds=0.5)
    try:
        await bus.publish(events.membership_changed(uuid.uuid4(), uuid.uuid4()))
    finally:
        await bus.close()

    assert "realtime publish failed" in [r.getMessage() for r in caplog.records]
