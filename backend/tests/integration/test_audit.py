"""Audit log: events written with each change, who may read them, and the
database guarantees (test database). Users and organizations: api_helpers.py."""

import asyncio
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.infrastructure.database import Database
from tests.integration.api_helpers import Api, error_code

pytestmark = pytest.mark.integration

CONFIDENTIAL_TITLE = "Payroll export leaks salaries"
CONFIDENTIAL_DESCRIPTION = "Contains confidential numbers"


def log(api: Api, user: str = "alice", org: str | None = None, query: str = "") -> Any:
    response = api.call("GET", f"/organization/audit-events{query}", user, org or api.acme)
    assert response.status_code == 200, response.text
    return response.json()


def actions(api: Api, **kwargs: Any) -> list[str]:
    return [event["action"] for event in log(api, **kwargs)["items"]]


def history(api: Api, user: str, number: int = 1) -> list[dict[str, Any]]:
    response = api.call("GET", f"/tickets/{number}/history", user, api.acme)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def user_id(api: Api, user: str) -> str:
    return str(api.call("GET", "/me", user).json()["id"])


def members(api: Api) -> dict[str, str]:
    items = api.call("GET", "/organization/members", "alice", api.acme).json()["items"]
    return {m["username"]: m["membershipId"] for m in items}


def create_ticket(api: Api, user: str = "emma") -> None:
    response = api.call(
        "POST",
        "/tickets",
        user,
        api.acme,
        json={"title": CONFIDENTIAL_TITLE, "description": CONFIDENTIAL_DESCRIPTION},
    )
    assert response.status_code == 201, response.text


# --- organization and membership events ------------------------------------------------


def test_setup_is_recorded(api: Api) -> None:
    events = log(api)["items"]
    # Newest first: emma added, sam added, alice added as first admin, org created.
    assert [e["action"] for e in events] == [
        "membership.added",
        "membership.added",
        "membership.added",
        "organization.created",
    ]
    created = events[-1]
    assert created["actor"]["username"] == "super"
    assert (created["targetType"], created["targetId"]) == ("organization", api.acme)
    assert created["changes"] == {"name": "Acme", "slug": "acme"}
    assert events[0]["changes"] == {"userId": user_id(api, "emma"), "role": "EMPLOYEE"}
    assert events[0]["actor"]["username"] == "alice"
    assert set(events[0]) == {
        "id",
        "action",
        "actor",
        "targetType",
        "targetId",
        "changes",
        "requestId",
        "createdAt",
    }


def test_event_links_to_the_request(api: Api) -> None:
    response = api.call("PATCH", "/organization", "alice", api.acme, json={"name": "Acme Corp"})
    assert response.status_code == 200
    event = log(api)["items"][0]
    assert event["action"] == "organization.renamed"
    assert event["changes"] == {"name": {"from": "Acme", "to": "Acme Corp"}}
    assert event["requestId"] == response.headers["X-Request-Id"]


def test_role_change_and_removal(api: Api) -> None:
    sam = members(api)["sam"]
    assert (
        api.call(
            "PATCH", f"/organization/members/{sam}", "alice", api.acme, json={"role": "EMPLOYEE"}
        ).status_code
        == 200
    )
    assert api.call("DELETE", f"/organization/members/{sam}", "alice", api.acme).status_code == 204

    removed, changed = log(api)["items"][:2]
    assert (changed["action"], changed["targetId"]) == ("membership.role_changed", sam)
    assert changed["changes"] == {
        "userId": user_id(api, "sam"),
        "role": {"from": "SUPPORT_AGENT", "to": "EMPLOYEE"},
    }
    assert (removed["action"], removed["targetId"]) == ("membership.removed", sam)
    assert removed["changes"] == {"userId": user_id(api, "sam"), "role": "EMPLOYEE"}


def test_no_change_no_event(api: Api) -> None:
    before = log(api)["total"]
    sam = members(api)["sam"]
    api.call("PATCH", "/organization", "alice", api.acme, json={"name": "Acme"})
    api.call(
        "PATCH", f"/organization/members/{sam}", "alice", api.acme, json={"role": "SUPPORT_AGENT"}
    )
    assert log(api)["total"] == before


def test_failed_change_writes_no_event(api: Api) -> None:
    before = log(api)["total"]
    alice = members(api)["alice"]
    response = api.call(
        "PATCH", f"/organization/members/{alice}", "alice", api.acme, json={"role": "EMPLOYEE"}
    )
    assert (response.status_code, error_code(response)) == (409, "LAST_ORG_ADMIN")
    create_ticket(api)
    response = api.call("PATCH", "/tickets/1", "sam", api.acme, json={"status": "IN_PROGRESS"})
    assert (response.status_code, error_code(response)) == (409, "ASSIGNEE_REQUIRED")
    assert log(api)["total"] == before + 1  # only ticket.created


# --- ticket events -------------------------------------------------------------------


def test_one_patch_records_each_kind_of_change(api: Api) -> None:
    create_ticket(api)
    sam = user_id(api, "sam")
    response = api.call(
        "PATCH",
        "/tickets/1",
        "sam",
        api.acme,
        json={
            "title": "Renamed",
            "priority": "HIGH",
            "category": "SOFTWARE",
            "assigneeId": sam,
            "status": "IN_PROGRESS",
        },
    )
    assert response.status_code == 200, response.text

    events = history(api, "alice")
    assert [e["action"] for e in events] == [
        "ticket.created",
        "ticket.updated",
        "ticket.assignee_changed",
        "ticket.status_changed",
    ]
    created, updated, assigned, status = events
    assert created["actor"]["username"] == "emma"
    assert created["changes"] == {"number": 1, "priority": "MEDIUM", "category": None}
    assert updated["changes"] == {
        "title": {"changed": True},
        "priority": {"from": "MEDIUM", "to": "HIGH"},
        "category": {"from": None, "to": "SOFTWARE"},
    }
    assert assigned["changes"] == {"assigneeId": {"from": None, "to": sam}}
    assert status["changes"] == {"status": {"from": "OPEN", "to": "IN_PROGRESS"}}
    assert {e["actor"]["username"] for e in events[1:]} == {"sam"}
    assert set(status) == {"id", "action", "actor", "changes", "createdAt"}


def test_ticket_text_never_enters_the_log(api: Api) -> None:
    create_ticket(api)
    api.call(
        "PATCH",
        "/tickets/1",
        "emma",
        api.acme,
        json={"title": CONFIDENTIAL_TITLE + " v2", "description": CONFIDENTIAL_DESCRIPTION + " v2"},
    )
    api.call("PATCH", "/tickets/1", "sam", api.acme, json={"affectedService": "Payroll"})

    dumped = json.dumps([log(api), history(api, "alice")])
    for word in ("Payroll", "salaries", "confidential"):
        assert word not in dumped
    updates = [e["changes"] for e in history(api, "alice") if e["action"] == "ticket.updated"]
    assert updates == [
        {"title": {"changed": True}, "description": {"changed": True}},
        {"affectedService": {"changed": True}},
    ]


def test_requester_reply_status_change_is_recorded(api: Api) -> None:
    create_ticket(api)
    api.call("PATCH", "/tickets/1", "sam", api.acme, json={"status": "WAITING_FOR_EMPLOYEE"})
    api.call("POST", "/tickets/1/comments", "emma", api.acme, json={"body": "Done"})

    last = history(api, "emma")[-1]
    assert (last["action"], last["actor"]["username"]) == ("ticket.status_changed", "emma")
    assert last["changes"] == {"status": {"from": "WAITING_FOR_EMPLOYEE", "to": "OPEN"}}


def test_empty_patch_records_nothing(api: Api) -> None:
    create_ticket(api)
    api.call("PATCH", "/tickets/1", "sam", api.acme, json={"priority": "MEDIUM"})
    api.call("PATCH", "/tickets/1", "sam", api.acme, json={})
    assert [e["action"] for e in history(api, "sam")] == ["ticket.created"]


# --- reading ---------------------------------------------------------------------------


@pytest.mark.parametrize("user", ["sam", "emma"])
def test_only_admins_read_the_log(api: Api, user: str) -> None:
    response = api.call("GET", "/organization/audit-events", user, api.acme)
    assert response.status_code == 403


def test_log_is_isolated_between_organizations(api: Api) -> None:
    create_ticket(api)
    globex = log(api, "oscar", api.globex)["items"]
    assert {e["action"] for e in globex} == {"organization.created", "membership.added"}
    assert all(api.acme not in json.dumps(e) for e in globex)
    assert api.call("GET", "/organization/audit-events", "oscar", api.acme).status_code == 403


def test_log_filters_and_pagination(api: Api) -> None:
    create_ticket(api)
    tickets = log(api, query="?targetType=ticket")
    assert [e["action"] for e in tickets["items"]] == ["ticket.created"]
    ticket_id = tickets["items"][0]["targetId"]
    assert log(api, query=f"?targetId={ticket_id}")["total"] == 1
    page = log(api, query="?pageSize=2&page=2")
    assert (page["total"], len(page["items"]), page["pageSize"]) == (5, 2, 2)


@pytest.mark.parametrize("query", ["?targetType=user", "?targetId=x", "?pageSize=0"])
def test_invalid_log_parameters(api: Api, query: str) -> None:
    response = api.call("GET", f"/organization/audit-events{query}", "alice", api.acme)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


def test_history_follows_ticket_visibility(api: Api) -> None:
    create_ticket(api, "sam")
    response = api.call("GET", "/tickets/1/history", "emma", api.acme)
    assert (response.status_code, error_code(response)) == (404, "TICKET_NOT_FOUND")
    assert api.call("GET", "/tickets/1/history", "oscar", api.acme).status_code == 403
    assert [e["action"] for e in history(api, "sam")] == ["ticket.created"]


# --- database guarantees -----------------------------------------------------------------


async def _execute(url: str, sql: str, **params: Any) -> None:
    database = Database(url)
    try:
        async with database.session() as session:
            await session.execute(text(sql), params)
    finally:
        await database.close()


def test_events_cannot_be_updated(api: Api, migrated_database_url: str) -> None:
    with pytest.raises(DBAPIError, match="cannot be updated"):
        asyncio.run(_execute(migrated_database_url, "UPDATE audit_events SET changes = '{}'"))


def test_unknown_action_is_rejected(api: Api, migrated_database_url: str) -> None:
    actor = user_id(api, "alice")
    with pytest.raises(IntegrityError, match="action_valid"):
        asyncio.run(
            _execute(
                migrated_database_url,
                "INSERT INTO audit_events (organization_id, actor_id, action, target_type, "
                "target_id) VALUES (:org, :actor, 'ticket.deleted', 'ticket', :target)",
                org=api.acme,
                actor=actor,
                target=uuid.uuid4(),
            )
        )


def test_deleting_an_organization_removes_its_events(api: Api, migrated_database_url: str) -> None:
    asyncio.run(
        _execute(migrated_database_url, "DELETE FROM organizations WHERE id = :id", id=api.acme)
    )
    assert log(api, "oscar", api.globex)["total"] == 2
