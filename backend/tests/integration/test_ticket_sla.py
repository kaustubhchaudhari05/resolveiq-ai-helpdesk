"""Ticket SLA: deadlines through the API, the scheduled breach check, the
notification cleanup, and the list filter."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command

from app.infrastructure.tasks.celery_app import NOTIFICATIONS_CLEANUP_TASK, SLA_CHECK_TASK
from app.jobs import check_sla, cleanup_notifications, create_worker_app
from app.modules.realtime.bus import InMemoryEventBus
from app.modules.realtime.events import EventType
from tests.conftest import make_settings
from tests.integration.ai_helpers import sql
from tests.integration.api_helpers import Api
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration

TICKET = {"title": "VPN drops every hour", "description": "Since the client update."}
HOUR = timedelta(hours=1)


def at(value: str) -> datetime:
    return datetime.fromisoformat(value)


def create(api: Api, user: str = "emma", **fields: Any) -> dict[str, Any]:
    response = api.call("POST", "/tickets", user, api.acme, json={**TICKET, **fields})
    assert response.status_code == 201, response.text
    return dict(response.json())


def get(api: Api, number: int, user: str = "sam") -> dict[str, Any]:
    response = api.call("GET", f"/tickets/{number}", user, api.acme)
    assert response.status_code == 200, response.text
    return dict(response.json())


def patch(api: Api, number: int, user: str, **body: Any) -> dict[str, Any]:
    response = api.call("PATCH", f"/tickets/{number}", user, api.acme, json=body)
    assert response.status_code == 200, response.text
    return dict(response.json())


def comment(api: Api, number: int, user: str, *, internal: bool = False) -> None:
    response = api.call(
        "POST",
        f"/tickets/{number}/comments",
        user,
        api.acme,
        json={"body": "Checking.", "isInternal": internal},
    )
    assert response.status_code == 201, response.text


def user_id(api: Api, name: str) -> str:
    return str(api.members("alice", api.acme)[name]["userId"])


def start_as_sam(api: Api, number: int) -> None:
    patch(api, number, "sam", assigneeId=user_id(api, "sam"), status="IN_PROGRESS")


def move_deadlines(url: str, number: int, org: str, *, by: timedelta) -> None:
    """Shift both deadlines of a ticket (into the past with a negative `by`)."""
    sql(
        url,
        "UPDATE tickets SET first_response_due_at = first_response_due_at + :by, "
        "resolution_due_at = resolution_due_at + :by "
        "WHERE organization_id = :org AND number = :number",
        by=by,
        org=org,
        number=number,
    )


def run_check(url: str, bus: InMemoryEventBus | None = None) -> int:
    settings = make_settings(database_url=url)
    events = bus or InMemoryEventBus()
    return asyncio.run(check_sla(settings, lambda: events))


def inbox(api: Api, user: str, org: str | None = None) -> list[dict[str, Any]]:
    response = api.call("GET", "/notifications", user, org or api.acme)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def listed(api: Api, user: str = "sam", **params: Any) -> list[int]:
    response = api.call("GET", "/tickets", user, api.acme, params=params)
    assert response.status_code == 200, response.text
    return [item["number"] for item in response.json()["items"]]


# --- deadlines ----------------------------------------------------------------------------


def test_new_ticket_gets_deadlines_from_its_priority(api: Api) -> None:
    medium = create(api)
    critical = create(api, "sam", priority="CRITICAL")

    for ticket, response_hours, resolution_hours in ((medium, 8, 72), (critical, 1, 4)):
        created = at(ticket["createdAt"])
        assert at(ticket["sla"]["firstResponseDueAt"]) == created + response_hours * HOUR
        assert at(ticket["sla"]["resolutionDueAt"]) == created + resolution_hours * HOUR
        assert ticket["sla"]["firstRespondedAt"] is None
        assert ticket["sla"]["pausedAt"] is None
        assert ticket["sla"]["responseBreached"] is False
        assert ticket["sla"]["resolutionBreached"] is False

    listing = api.call("GET", "/tickets", "sam", api.acme).json()["items"]
    assert all("sla" in item for item in listing)


def test_priority_change_recalculates_the_deadlines(api: Api) -> None:
    ticket = create(api)

    changed = patch(api, ticket["number"], "sam", priority="HIGH")

    created = at(ticket["createdAt"])
    assert at(changed["sla"]["firstResponseDueAt"]) == created + 4 * HOUR
    assert at(changed["sla"]["resolutionDueAt"]) == created + 24 * HOUR


def test_public_staff_comment_is_the_first_response(api: Api) -> None:
    number = create(api)["number"]

    comment(api, number, "emma")
    comment(api, number, "sam", internal=True)
    assert get(api, number)["sla"]["firstRespondedAt"] is None

    comment(api, number, "sam")
    responded = get(api, number)["sla"]["firstRespondedAt"]
    assert responded is not None

    comment(api, number, "alice")
    assert get(api, number)["sla"]["firstRespondedAt"] == responded


def test_staff_asking_the_employee_is_a_response_and_pauses(
    api: Api, migrated_database_url: str
) -> None:
    ticket = create(api)
    number = ticket["number"]
    start_as_sam(api, number)
    assert get(api, number)["sla"]["firstRespondedAt"] is None

    waiting = patch(api, number, "sam", status="WAITING_FOR_EMPLOYEE")
    assert waiting["sla"]["firstRespondedAt"] is not None
    assert waiting["sla"]["pausedAt"] is not None
    due_before = at(waiting["sla"]["resolutionDueAt"])

    # Pretend the ticket has been waiting for two hours.
    sql(
        migrated_database_url,
        "UPDATE tickets SET sla_paused_at = sla_paused_at - interval '2 hours' "
        "WHERE organization_id = :org AND number = :number",
        org=api.acme,
        number=number,
    )
    comment(api, number, "emma")  # the reply sends it back to work

    resumed = get(api, number)
    assert resumed["status"] == "IN_PROGRESS"
    assert resumed["sla"]["pausedAt"] is None
    moved = at(resumed["sla"]["resolutionDueAt"]) - due_before
    assert 2 * HOUR <= moved < 2 * HOUR + timedelta(minutes=1)


# --- the scheduled check ------------------------------------------------------------------


def test_missed_response_notifies_the_assignee_once(api: Api, migrated_database_url: str) -> None:
    ticket = create(api)
    number = ticket["number"]
    start_as_sam(api, number)
    updated_at = get(api, number)["updatedAt"]
    move_deadlines(migrated_database_url, number, api.acme, by=-9 * HOUR)  # response missed
    bus = InMemoryEventBus()

    assert run_check(migrated_database_url, bus) == 1

    marked = get(api, number)
    assert marked["sla"]["responseBreached"] is True
    assert marked["sla"]["resolutionBreached"] is False
    assert marked["updatedAt"] == updated_at  # nobody edited the ticket

    [notice] = [n for n in inbox(api, "sam") if n["kind"] == "ticket.sla_breached"]
    assert notice["ticketNumber"] == number
    assert notice["actor"] is None
    assert notice["data"] == {"deadline": "response"}
    assert not [n for n in inbox(api, "alice") if n["kind"] == "ticket.sla_breached"]
    assert not [n for n in inbox(api, "emma") if n["kind"] == "ticket.sla_breached"]

    history = api.call("GET", f"/tickets/{number}/history", "emma", api.acme).json()["items"]
    [event] = [e for e in history if e["action"] == "ticket.sla_breached"]
    assert event["actor"] is None
    assert event["changes"]["deadline"] == "response"
    assert at(event["changes"]["dueAt"]) == at(marked["sla"]["firstResponseDueAt"])

    types = [e.type for e in bus.published]
    assert types == [EventType.TICKET_CHANGED, EventType.NOTIFICATION_CREATED]
    assert bus.published[0].payload["ticketNumber"] == number
    assert bus.published[1].audience.user_ids == frozenset({uuid.UUID(user_id(api, "sam"))})

    # Idempotent: a second run marks nothing and sends nothing.
    again = InMemoryEventBus()
    assert run_check(migrated_database_url, again) == 0
    assert again.published == []
    assert len([n for n in inbox(api, "sam") if n["kind"] == "ticket.sla_breached"]) == 1


def test_unassigned_breach_notifies_the_admins_of_that_organization(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api)["number"]
    move_deadlines(migrated_database_url, number, api.acme, by=-100 * HOUR)  # both missed

    assert run_check(migrated_database_url) == 2

    deadlines = sorted(
        n["data"]["deadline"] for n in inbox(api, "alice") if n["kind"] == "ticket.sla_breached"
    )
    assert deadlines == ["resolution", "response"]
    assert not inbox(api, "sam")
    assert not inbox(api, "oscar", api.globex)
    ticket = get(api, number)
    assert ticket["sla"]["responseBreached"] and ticket["sla"]["resolutionBreached"]


def test_assignee_who_left_falls_back_to_the_admins(api: Api, migrated_database_url: str) -> None:
    number = create(api)["number"]
    start_as_sam(api, number)
    membership = api.members("alice", api.acme)["sam"]["membershipId"]
    assert (
        api.call("DELETE", f"/organization/members/{membership}", "alice", api.acme).status_code
        == 204
    )
    move_deadlines(migrated_database_url, number, api.acme, by=-9 * HOUR)

    run_check(migrated_database_url)

    assert [n["kind"] for n in inbox(api, "alice")] == ["ticket.sla_breached"]


def test_answered_waiting_and_resolved_tickets_are_not_marked(
    api: Api, migrated_database_url: str
) -> None:
    answered = create(api)["number"]
    comment(api, answered, "sam")
    waiting = create(api)["number"]
    start_as_sam(api, waiting)
    patch(api, waiting, "sam", status="WAITING_FOR_EMPLOYEE")
    resolved = create(api)["number"]
    start_as_sam(api, resolved)
    patch(api, resolved, "sam", status="RESOLVED")
    for number in (answered, waiting, resolved):
        move_deadlines(migrated_database_url, number, api.acme, by=-9 * HOUR)

    assert run_check(migrated_database_url) == 0

    # The answered ticket's resolution deadline is still checked.
    move_deadlines(migrated_database_url, answered, api.acme, by=-100 * HOUR)
    assert run_check(migrated_database_url) == 1
    sla = get(api, answered)["sla"]
    assert (sla["responseBreached"], sla["resolutionBreached"]) == (False, True)


def test_lowering_the_priority_clears_a_breach_with_a_later_deadline(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api, "sam", priority="CRITICAL")["number"]
    move_deadlines(migrated_database_url, number, api.acme, by=-2 * HOUR)  # 1 h response missed
    run_check(migrated_database_url)
    assert get(api, number)["sla"]["responseBreached"] is True

    lowered = patch(api, number, "sam", priority="LOW")  # 24 h from creation

    assert lowered["sla"]["responseBreached"] is False


def test_celery_beat_schedules_the_check_and_the_cleanup(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api)["number"]
    move_deadlines(migrated_database_url, number, api.acme, by=-9 * HOUR)
    bus = InMemoryEventBus()
    settings = make_settings(database_url=migrated_database_url)
    worker = create_worker_app(settings, new_bus=lambda: bus)

    worker.tasks[SLA_CHECK_TASK].apply().get()
    worker.tasks[NOTIFICATIONS_CLEANUP_TASK].apply().get()

    assert get(api, number)["sla"]["responseBreached"] is True
    assert {entry["task"] for entry in worker.conf.beat_schedule.values()} == {
        SLA_CHECK_TASK,
        NOTIFICATIONS_CLEANUP_TASK,
    }


# --- list filter and sort -----------------------------------------------------------------


def test_list_filters_breached_and_due_soon(api: Api, migrated_database_url: str) -> None:
    breached = create(api)["number"]
    soon = create(api)["number"]
    later = create(api)["number"]
    move_deadlines(migrated_database_url, breached, api.acme, by=-100 * HOUR)
    run_check(migrated_database_url)
    # Response due in an hour (8 h target, 7 h gone).
    move_deadlines(migrated_database_url, soon, api.acme, by=-7 * HOUR)

    assert listed(api, sla="breached") == [breached]
    assert listed(api, sla="due_soon") == [soon]
    assert later not in listed(api, sla="due_soon")
    assert listed(api, "emma", sla="breached") == [breached]  # her own ticket
    assert listed(api, "alice", sla="breached") == [breached]

    response = api.call("GET", "/tickets", "sam", api.acme, params={"sla": "late"})
    assert response.status_code == 422


def test_list_sorts_by_resolution_deadline(api: Api, migrated_database_url: str) -> None:
    first = create(api)["number"]
    second = create(api)["number"]
    third = create(api)["number"]
    move_deadlines(migrated_database_url, third, api.acme, by=-10 * HOUR)
    move_deadlines(migrated_database_url, first, api.acme, by=10 * HOUR)

    assert listed(api, sort="resolutionDueAt") == [third, second, first]
    assert listed(api, sort="-resolutionDueAt") == [first, second, third]


def test_breached_filter_stays_in_the_organization(api: Api, migrated_database_url: str) -> None:
    number = create(api)["number"]
    move_deadlines(migrated_database_url, number, api.acme, by=-100 * HOUR)
    run_check(migrated_database_url)

    response = api.call("GET", "/tickets", "oscar", api.globex, params={"sla": "breached"})
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_organization_audit_log_shows_the_system_event(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api)["number"]
    move_deadlines(migrated_database_url, number, api.acme, by=-9 * HOUR)
    run_check(migrated_database_url)

    response = api.call("GET", "/organization/audit-events", "alice", api.acme)
    assert response.status_code == 200, response.text
    [event] = [e for e in response.json()["items"] if e["action"] == "ticket.sla_breached"]
    assert event["actor"] is None
    assert event["targetType"] == "ticket"


# --- notification cleanup -----------------------------------------------------------------


def test_cleanup_deletes_notifications_older_than_90_days(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api)["number"]
    start_as_sam(api, number)  # emma: status changed
    comment(api, number, "sam")  # emma: commented
    [newest, oldest] = inbox(api, "emma")
    sql(
        migrated_database_url,
        "UPDATE notifications SET created_at = now() - interval '91 days' WHERE id = :id",
        id=oldest["id"],
    )
    settings = make_settings(database_url=migrated_database_url)

    assert asyncio.run(cleanup_notifications(settings)) == 1

    assert [n["id"] for n in inbox(api, "emma")] == [newest["id"]]
    now = datetime.now(UTC) + timedelta(days=91)
    assert asyncio.run(cleanup_notifications(settings, now=now)) == 1


# --- migration ----------------------------------------------------------------------------


def test_migration_back_fills_deadlines_and_downgrades_with_breaches(
    api: Api, migrated_database_url: str
) -> None:
    old = create(api)["number"]
    answered = create(api)["number"]
    comment(api, answered, "sam")
    waiting = create(api)["number"]
    start_as_sam(api, waiting)
    patch(api, waiting, "sam", status="WAITING_FOR_EMPLOYEE")
    move_deadlines(migrated_database_url, old, api.acme, by=-100 * HOUR)
    run_check(migrated_database_url)  # system audit events and notifications exist
    config = alembic_config(migrated_database_url)

    command.downgrade(config, "0009")
    try:
        sql(
            migrated_database_url,
            "UPDATE tickets SET created_at = created_at - interval '100 hours'",
        )
    finally:
        command.upgrade(config, "head")

    rows = {
        row[0]: tuple(row[1:])
        for row in sql(
            migrated_database_url,
            "SELECT number, created_at, first_response_due_at, resolution_due_at, "
            "first_responded_at, sla_paused_at, response_breached_at FROM tickets "
            "WHERE organization_id = :org",
            org=api.acme,
        )
    }
    for created, response_due, resolution_due, *_ in rows.values():
        assert response_due == created + 8 * HOUR
        assert resolution_due == created + 72 * HOUR
    assert rows[answered][3] is not None and rows[answered][5] is None
    assert rows[waiting][4] is not None and rows[waiting][5] is None  # paused: not marked
    assert rows[old][5] is not None  # marked silently
    assert not [n for n in inbox(api, "alice") if n["kind"] == "ticket.sla_breached"]
    assert run_check(migrated_database_url) == 0
