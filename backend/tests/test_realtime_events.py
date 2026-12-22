"""Realtime events (audiences, JSON) and the per-process connection hub."""

import json
import uuid

import pytest

from app.modules.realtime import events
from app.modules.realtime.bus import InMemoryEventBus
from app.modules.realtime.events import Audience, Event
from app.modules.realtime.hub import (
    MAX_QUEUED_MESSAGES,
    Connection,
    ConnectionHub,
    Signal,
)

ORG = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
OTHER_ORG = uuid.UUID("00000000-0000-0000-0000-0000000000b2")
REQUESTER = uuid.UUID("00000000-0000-0000-0000-000000000001")
STAFF = uuid.UUID("00000000-0000-0000-0000-000000000002")
EMPLOYEE = uuid.UUID("00000000-0000-0000-0000-000000000003")


def connection(user: uuid.UUID, *, staff: bool = False, org: uuid.UUID = ORG) -> Connection:
    return Connection(user_id=user, organization_id=org, is_staff=staff)


def drain(conn: Connection) -> list[str | Signal]:
    items: list[str | Signal] = []
    while not conn.queue.empty():
        items.append(conn.queue.get_nowait())
    return items


# --- audiences -------------------------------------------------------------------------


def test_ticket_changed_goes_to_staff_and_the_requester() -> None:
    event = events.ticket_changed(ORG, 7, REQUESTER, "2026-12-22T10:00:00+00:00")

    assert event.audience.includes(REQUESTER, is_staff=False)
    assert event.audience.includes(STAFF, is_staff=True)
    assert not event.audience.includes(EMPLOYEE, is_staff=False)
    assert json.loads(event.client_message()) == {
        "type": "ticket.changed",
        "ticketNumber": 7,
        "updatedAt": "2026-12-22T10:00:00+00:00",
    }


@pytest.mark.parametrize(("internal", "requester_hears"), [(True, False), (False, True)])
def test_internal_comments_are_for_staff_only(internal: bool, requester_hears: bool) -> None:
    event = events.ticket_commented(ORG, 7, REQUESTER, is_internal=internal)

    assert event.audience.includes(REQUESTER, is_staff=False) is requester_hears
    assert event.audience.includes(STAFF, is_staff=True)


def test_analysis_events_are_for_staff_only() -> None:
    event = events.ai_analysis_changed(ORG, 7, "SUCCEEDED")

    assert event.audience == Audience(staff=True)


@pytest.mark.parametrize("visible", [True, False])
def test_document_events_reach_employees_only_for_shared_documents(visible: bool) -> None:
    document_id = uuid.uuid4()
    event = events.knowledge_document_changed(
        ORG, document_id, index_status=None, visible_to_everyone=visible
    )

    assert event.audience.includes(EMPLOYEE, is_staff=False) is visible
    assert event.audience.includes(STAFF, is_staff=True)
    assert event.payload == {"documentId": str(document_id), "indexStatus": None}


def test_membership_events_go_to_that_user_only() -> None:
    event = events.membership_changed(ORG, EMPLOYEE)

    assert event.audience.includes(EMPLOYEE, is_staff=False)
    assert not event.audience.includes(STAFF, is_staff=True)
    assert json.loads(event.client_message()) == {"type": "membership.changed"}


# --- JSON transport ----------------------------------------------------------------------


def test_events_survive_the_json_round_trip() -> None:
    event = events.ticket_commented(ORG, 3, REQUESTER, is_internal=False)

    assert Event.from_json(event.to_json()) == event
    assert Event.from_json(event.to_json().encode()) == event


@pytest.mark.parametrize(
    "data",
    [
        "not json",
        "[]",
        json.dumps({"type": "nope", "organizationId": str(ORG), "audience": {}, "payload": {}}),
        json.dumps(
            {
                "type": "ticket.changed",
                "organizationId": str(ORG),
                "audience": {"staff": True, "everyone": False, "userIds": []},
                "payload": {"nested": {"a": 1}},
            }
        ),
    ],
)
def test_malformed_events_are_rejected(data: str) -> None:
    with pytest.raises((ValueError, KeyError, TypeError)):
        Event.from_json(data)


# --- hub ---------------------------------------------------------------------------------


def test_hub_delivers_only_to_the_audience_in_the_organization() -> None:
    hub = ConnectionHub()
    requester, staff, employee = (
        connection(REQUESTER),
        connection(STAFF, staff=True),
        connection(EMPLOYEE),
    )
    foreign_staff = connection(STAFF, staff=True, org=OTHER_ORG)
    for conn in (requester, staff, employee, foreign_staff):
        assert hub.register(conn)

    hub.dispatch(events.ticket_changed(ORG, 1, REQUESTER, "t"))

    assert len(drain(requester)) == 1
    assert len(drain(staff)) == 1
    assert drain(employee) == []
    assert drain(foreign_staff) == []


def test_hub_limits_connections_per_user() -> None:
    hub = ConnectionHub(max_per_user=2)
    first, second, third = connection(STAFF), connection(STAFF), connection(STAFF)

    assert hub.register(first)
    assert hub.register(second)
    assert not hub.register(third)
    assert hub.connection_count() == 2

    hub.unregister(first)
    hub.unregister(first)  # twice is harmless
    assert hub.register(third)
    assert hub.connection_count() == 2


def test_membership_change_asks_the_connection_to_recheck_first() -> None:
    hub = ConnectionHub()
    conn = connection(EMPLOYEE)
    hub.register(conn)

    hub.dispatch(events.membership_changed(ORG, EMPLOYEE))

    assert drain(conn) == [Signal.RECHECK_MEMBERSHIP, '{"type": "membership.changed"}']


def test_slow_connection_is_marked_overloaded_once() -> None:
    hub = ConnectionHub()
    conn = connection(STAFF, staff=True)
    hub.register(conn)

    for number in range(MAX_QUEUED_MESSAGES + 10):
        hub.dispatch(events.ai_analysis_changed(ORG, number, "PENDING"))

    items = drain(conn)
    assert len(items) == MAX_QUEUED_MESSAGES + 1
    assert items[-1] is Signal.OVERLOADED
    assert Signal.OVERLOADED not in items[:-1]


@pytest.mark.anyio
async def test_in_memory_bus_records_and_delivers() -> None:
    bus = InMemoryEventBus()
    received: list[Event] = []
    event = events.ai_analysis_changed(ORG, 1, "RUNNING")

    await bus.publish(event)  # before start: recorded only
    await bus.start(received.append)
    await bus.publish(event)
    await bus.close()
    await bus.publish(event)

    assert bus.published == [event, event, event]
    assert received == [event]


def test_notification_events_go_to_the_recipient_only() -> None:
    notification_id = uuid.uuid4()
    event = events.notification_created(ORG, EMPLOYEE, notification_id)

    assert event.audience.includes(EMPLOYEE, is_staff=False)
    assert not event.audience.includes(STAFF, is_staff=True)
    assert json.loads(event.client_message()) == {
        "type": "notification.created",
        "notificationId": str(notification_id),
    }
