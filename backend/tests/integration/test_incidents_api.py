"""Incidents: staff-only management, ticket links, bulk resolve, suggestions,
audit, events and tenant isolation."""

from typing import Any

import pytest
from alembic import command

from app.modules.realtime.events import EventType
from tests.integration.ai_helpers import sql
from tests.integration.api_helpers import Api, error_code
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration

INCIDENT = {"title": "VPN gateway down", "description": "Gateway 2 rejects all logins."}


def create_incident(api: Api, user: str = "sam", **fields: Any) -> dict[str, Any]:
    response = api.call("POST", "/incidents", user, api.acme, json={**INCIDENT, **fields})
    assert response.status_code == 201, response.text
    return dict(response.json())


def create_ticket(api: Api, user: str = "emma", **fields: Any) -> int:
    body = {"title": "VPN does not connect", "description": "Since 9:00.", **fields}
    response = api.call("POST", "/tickets", user, api.acme, json=body)
    assert response.status_code == 201, response.text
    return int(response.json()["number"])


def link(api: Api, incident: int, *numbers: int, user: str = "sam") -> Any:
    return api.call(
        "POST",
        f"/incidents/{incident}/tickets",
        user,
        api.acme,
        json={"ticketNumbers": list(numbers)},
    )


def patch(api: Api, number: int, user: str = "sam", **body: Any) -> Any:
    return api.call("PATCH", f"/incidents/{number}", user, api.acme, json=body)


def ticket(api: Api, number: int, user: str = "sam") -> dict[str, Any]:
    response = api.call("GET", f"/tickets/{number}", user, api.acme)
    assert response.status_code == 200, response.text
    return dict(response.json())


def user_id(api: Api, name: str) -> str:
    return str(api.members("alice", api.acme)[name]["userId"])


def audit(api: Api, **params: Any) -> list[dict[str, Any]]:
    response = api.call("GET", "/organization/audit-events", "alice", api.acme, params=params)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


# --- create, read, permissions ------------------------------------------------------------


def test_staff_create_incidents_numbered_per_organization(api: Api) -> None:
    first = create_incident(api, affectedService="VPN", ownerId=user_id(api, "alice"))

    assert first["number"] == 1
    assert first["status"] == "INVESTIGATING"
    assert first["severity"] == "SEV3"
    assert first["affectedService"] == "VPN"
    assert first["owner"]["username"] == "alice"
    assert first["createdBy"]["username"] == "sam"
    assert first["description"] == INCIDENT["description"]
    assert first["resolvedAt"] is None
    assert (first["linkedTicketCount"], first["openTicketCount"]) == (0, 0)
    assert create_incident(api, "alice", severity="SEV1")["number"] == 2
    other = api.call("POST", "/incidents", "oscar", api.globex, json=INCIDENT)
    assert other.status_code == 201
    assert other.json()["number"] == 1


def test_employees_cannot_use_incidents(api: Api) -> None:
    create_incident(api)

    assert api.call("POST", "/incidents", "emma", api.acme, json=INCIDENT).status_code == 403
    assert api.call("GET", "/incidents", "emma", api.acme).status_code == 403
    assert api.call("GET", "/incidents/1", "emma", api.acme).status_code == 403
    assert api.call("GET", "/incidents/1/tickets", "emma", api.acme).status_code == 403
    assert patch(api, 1, "emma", title="x").status_code == 403
    assert link(api, 1, 1, user="emma").status_code == 403


def test_other_organizations_cannot_see_an_incident(api: Api) -> None:
    create_incident(api)

    assert api.call("GET", "/incidents/1", "oscar", api.globex).status_code == 404
    assert error_code(api.call("GET", "/incidents/1", "oscar", api.globex)) == "INCIDENT_NOT_FOUND"
    assert api.call("GET", "/incidents/1", "oscar", api.acme).status_code == 403
    assert api.call("GET", "/incidents", "oscar", api.globex).json()["items"] == []


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"title": ""}, 422, "VALIDATION_ERROR"),
        ({"severity": "SEV5"}, 422, "VALIDATION_ERROR"),
        ({"extra": 1}, 422, "VALIDATION_ERROR"),
        ({"description": "x" * 10_001}, 422, "VALIDATION_ERROR"),
    ],
)
def test_invalid_incidents_are_rejected(
    api: Api, body: dict[str, Any], status: int, code: str
) -> None:
    response = api.call("POST", "/incidents", "sam", api.acme, json={**INCIDENT, **body})
    assert response.status_code == status
    assert error_code(response) == code


def test_owner_must_be_staff_of_the_organization(api: Api) -> None:
    response = api.call(
        "POST", "/incidents", "sam", api.acme, json={**INCIDENT, "ownerId": user_id(api, "emma")}
    )
    assert response.status_code == 422
    assert error_code(response) == "INVALID_OWNER"


def test_list_filters_by_status_newest_first(api: Api) -> None:
    create_incident(api)
    create_incident(api)
    assert patch(api, 1, status="RESOLVED").status_code == 200

    def numbers(**params: Any) -> list[int]:
        response = api.call("GET", "/incidents", "sam", api.acme, params=params)
        assert response.status_code == 200, response.text
        return [item["number"] for item in response.json()["items"]]

    assert numbers() == [2, 1]
    assert numbers(status="RESOLVED") == [1]
    assert numbers(status=["INVESTIGATING", "MONITORING"]) == [2]


# --- updates ------------------------------------------------------------------------------


def test_update_fields_and_status_with_audit_without_text(api: Api) -> None:
    create_incident(api)

    response = patch(
        api,
        1,
        title="VPN gateway 2 down",
        description="New detail.",
        severity="SEV1",
        status="IDENTIFIED",
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "IDENTIFIED"
    assert response.json()["resolvedTicketNumbers"] == []

    resolved = patch(api, 1, status="RESOLVED").json()
    assert resolved["resolvedAt"] is not None
    reopened = patch(api, 1, status="INVESTIGATING").json()
    assert reopened["resolvedAt"] is None

    events = audit(api, targetType="incident")
    actions = [e["action"] for e in reversed(events)]
    assert actions == [
        "incident.created",
        "incident.updated",
        "incident.status_changed",
        "incident.status_changed",
        "incident.status_changed",
    ]
    updated = next(e for e in events if e["action"] == "incident.updated")
    assert updated["changes"] == {
        "title": {"changed": True},
        "description": {"changed": True},
        "severity": {"from": "SEV3", "to": "SEV1"},
    }
    assert "New detail." not in str(events)


def test_null_title_and_resolve_without_resolving_are_rejected(api: Api) -> None:
    create_incident(api)

    assert patch(api, 1, title=None).status_code == 422
    response = patch(api, 1, status="MONITORING", resolveLinkedTickets=True)
    assert response.status_code == 422
    assert error_code(response) == "RESOLVE_REQUIRES_STATUS"


# --- linking ------------------------------------------------------------------------------


def test_linking_shows_the_incident_on_the_ticket_and_in_its_history(api: Api) -> None:
    create_incident(api)
    first, second = create_ticket(api), create_ticket(api, "sam")

    response = link(api, 1, first, second, first)
    assert response.status_code == 200, response.text
    assert response.json()["linkedTicketCount"] == 2
    assert response.json()["openTicketCount"] == 2

    note = ticket(api, first, "emma")["incident"]
    assert note == {"number": 1, "title": INCIDENT["title"], "status": "INVESTIGATING"}
    history = api.call("GET", f"/tickets/{first}/history", "emma", api.acme).json()["items"]
    [event] = [e for e in history if e["action"] == "ticket.incident_changed"]
    assert event["changes"] == {"incidentNumber": {"from": None, "to": 1}}
    listed = api.call("GET", "/incidents/1/tickets", "sam", api.acme).json()
    assert [item["number"] for item in listed["items"]] == [second, first]

    # Linking again changes nothing.
    assert link(api, 1, first).json()["linkedTicketCount"] == 2
    history = api.call("GET", f"/tickets/{first}/history", "emma", api.acme).json()["items"]
    assert len([e for e in history if e["action"] == "ticket.incident_changed"]) == 1


def test_linking_is_all_or_nothing(api: Api) -> None:
    create_incident(api)
    create_incident(api)
    first, second = create_ticket(api), create_ticket(api)
    assert link(api, 2, second).status_code == 200

    missing = link(api, 1, first, 99)
    assert missing.status_code == 404
    assert error_code(missing) == "TICKET_NOT_FOUND"
    assert missing.json()["error"]["details"] == {"ticketNumbers": [99]}
    elsewhere = link(api, 1, first, second)
    assert elsewhere.status_code == 409
    assert error_code(elsewhere) == "TICKET_IN_OTHER_INCIDENT"
    assert elsewhere.json()["error"]["details"] == {"ticketNumbers": [second]}
    assert ticket(api, first)["incident"] is None


def test_link_limits(api: Api) -> None:
    create_incident(api)
    assert link(api, 1).status_code == 422
    assert link(api, 1, *range(1, 52)).status_code == 422


def test_other_organizations_tickets_cannot_be_linked(api: Api) -> None:
    create_incident(api)
    response = api.call(
        "POST", "/tickets", "oscar", api.globex, json={"title": "x", "description": "y"}
    )
    assert response.status_code == 201

    # Number 1 does not exist in Acme (Globex's #1 is not visible here).
    assert link(api, 1, 1).status_code == 404


def test_unlink(api: Api) -> None:
    create_incident(api)
    number = create_ticket(api)
    link(api, 1, number)

    response = api.call("DELETE", f"/incidents/1/tickets/{number}", "sam", api.acme)
    assert response.status_code == 204
    assert ticket(api, number)["incident"] is None
    again = api.call("DELETE", f"/incidents/1/tickets/{number}", "sam", api.acme)
    assert again.status_code == 404
    assert error_code(again) == "TICKET_NOT_LINKED"
    history = api.call("GET", f"/tickets/{number}/history", "sam", api.acme).json()["items"]
    changes = [e["changes"] for e in history if e["action"] == "ticket.incident_changed"]
    assert changes[-1] == {"incidentNumber": {"from": 1, "to": None}}


# --- resolving ----------------------------------------------------------------------------


def test_resolving_can_resolve_open_linked_tickets(api: Api) -> None:
    create_incident(api)
    waiting, opened, closed = create_ticket(api), create_ticket(api), create_ticket(api)
    sam = user_id(api, "sam")
    api.call(
        "PATCH",
        f"/tickets/{waiting}",
        "sam",
        api.acme,
        json={"assigneeId": sam, "status": "IN_PROGRESS"},
    )
    api.call(
        "PATCH", f"/tickets/{waiting}", "sam", api.acme, json={"status": "WAITING_FOR_EMPLOYEE"}
    )
    api.call("PATCH", f"/tickets/{closed}", "emma", api.acme, json={"status": "CLOSED"})
    assert link(api, 1, waiting, opened, closed).status_code == 200
    api.events.published.clear()

    response = patch(api, 1, status="RESOLVED", resolveLinkedTickets=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resolvedTicketNumbers"] == [waiting, opened]
    assert (body["linkedTicketCount"], body["openTicketCount"]) == (3, 0)
    assert [ticket(api, n)["status"] for n in (waiting, opened, closed)] == [
        "RESOLVED",
        "RESOLVED",
        "CLOSED",
    ]
    inbox = api.call("GET", "/notifications", "emma", api.acme).json()["items"]
    resolved_notices = [
        n for n in inbox if n["kind"] == "ticket.status_changed" and n["data"]["to"] == "RESOLVED"
    ]
    assert sorted(n["ticketNumber"] for n in resolved_notices) == [waiting, opened]
    types = [e.type for e in api.events.published]
    assert types.count(EventType.INCIDENT_CHANGED) == 1
    assert types.count(EventType.TICKET_CHANGED) == 2
    assert types.count(EventType.NOTIFICATION_CREATED) == 2


def test_resolving_without_the_option_leaves_tickets_alone(api: Api) -> None:
    create_incident(api)
    number = create_ticket(api)
    link(api, 1, number)

    assert patch(api, 1, status="RESOLVED").json()["resolvedTicketNumbers"] == []
    assert ticket(api, number)["status"] == "OPEN"
    assert ticket(api, number)["incident"]["status"] == "RESOLVED"


# --- suggestions --------------------------------------------------------------------------


def test_suggestions_match_service_open_and_unlinked(api: Api, migrated_database_url: str) -> None:
    create_incident(api, affectedService="VPN")
    same = create_ticket(api, affectedService="  vpn ")
    other_service = create_ticket(api, affectedService="Email")
    no_service = create_ticket(api)
    linked = create_ticket(api, affectedService="VPN")
    closed = create_ticket(api, affectedService="VPN")
    old = create_ticket(api, affectedService="VPN")
    link(api, 1, linked)
    api.call("PATCH", f"/tickets/{closed}", "emma", api.acme, json={"status": "CLOSED"})
    sql(
        migrated_database_url,
        "UPDATE tickets SET created_at = created_at - interval '3 days' "
        "WHERE organization_id = :org AND number = :number",
        org=api.acme,
        number=old,
    )

    response = api.call("GET", "/incidents/1/suggested-tickets", "sam", api.acme)

    assert response.status_code == 200, response.text
    assert [item["number"] for item in response.json()["items"]] == [same]
    assert {other_service, no_service}.isdisjoint(
        item["number"] for item in response.json()["items"]
    )
    create_incident(api)  # no affected service: nothing to match
    empty = api.call("GET", "/incidents/2/suggested-tickets", "sam", api.acme)
    assert empty.json() == {"items": []}
    assert api.call("GET", "/incidents/1/suggested-tickets", "emma", api.acme).status_code == 403


# --- events -------------------------------------------------------------------------------


def test_changes_are_announced_to_staff(api: Api) -> None:
    create_incident(api)
    number = create_ticket(api)
    api.events.published.clear()

    link(api, 1, number)

    [incident_event, ticket_event] = api.events.published
    assert incident_event.type is EventType.INCIDENT_CHANGED
    assert incident_event.payload == {"incidentNumber": 1}
    assert incident_event.audience.staff and not incident_event.audience.everyone
    assert not incident_event.audience.user_ids
    assert ticket_event.type is EventType.TICKET_CHANGED
    assert ticket_event.payload["ticketNumber"] == number


# --- migration ----------------------------------------------------------------------------


def test_downgrade_with_incidents_and_links(api: Api, migrated_database_url: str) -> None:
    create_incident(api)
    link(api, 1, create_ticket(api))
    config = alembic_config(migrated_database_url)

    command.downgrade(config, "0010")
    try:
        actions = sql(migrated_database_url, "SELECT DISTINCT action FROM audit_events")
    finally:
        command.upgrade(config, "head")

    assert ("incident.created",) not in actions
    assert ("ticket.incident_changed",) not in actions
    assert ("ticket.created",) in actions
