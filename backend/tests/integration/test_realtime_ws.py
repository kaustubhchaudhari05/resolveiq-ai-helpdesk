"""GET /api/v1/ws: authentication, membership, origin, limits and who hears what.

"Not received" is shown by triggering a later event the user does get: the next
message must be that one.
"""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.api.routes import realtime
from app.modules.realtime.hub import ConnectionHub
from tests.auth_helpers import make_token
from tests.integration.api_helpers import USERS, Api

pytestmark = pytest.mark.integration

WS = "/api/v1/ws"
TICKET = {"title": "Laptop fan is loud", "description": "It started this morning."}


def token(name: str, **claims: Any) -> str:
    return make_token(
        sub=USERS[name], preferred_username=name, email=f"{name}@example.test", **claims
    )


def auth(org: str, name: str, **claims: Any) -> dict[str, str]:
    return {"type": "auth", "token": token(name, **claims), "organizationId": org}


@contextmanager
def connected(api: Api, name: str, org: str, **claims: Any) -> Iterator[WebSocketTestSession]:
    with api.client.websocket_connect(WS) as ws:
        ws.send_json(auth(org, name, **claims))
        assert ws.receive_json() == {"type": "ready"}
        yield ws


def close_code(ws: WebSocketTestSession) -> int:
    with pytest.raises(WebSocketDisconnect) as info:
        ws.receive_json()
    return info.value.code


def create_ticket(api: Api, user: str, **fields: str) -> int:
    response = api.call("POST", "/tickets", user, api.acme, json={**TICKET, **fields})
    assert response.status_code == 201, response.text
    return int(response.json()["number"])


def upload(api: Api, visibility: str, name: str = "guide.txt") -> str:
    response = api.call(
        "POST",
        "/knowledge/documents",
        "alice",
        api.acme,
        files={"file": (name, f"Steps for {name}.".encode(), "text/plain")},
        data={"visibility": visibility},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def hub(api: Api) -> ConnectionHub:
    app: Any = api.client.app
    hub: ConnectionHub = app.state.hub
    return hub


# --- connecting ---------------------------------------------------------------------------


def test_member_connects_and_hears_their_ticket(api: Api) -> None:
    with connected(api, "emma", api.acme) as ws:
        assert hub(api).connection_count() == 1
        number = create_ticket(api, "emma")

        message = ws.receive_json()
        assert message["type"] == "ticket.changed"
        assert message["ticketNumber"] == number
        assert isinstance(message["updatedAt"], str)
    assert hub(api).connection_count() == 0


def test_staff_hear_new_tickets_and_their_analysis(api: Api) -> None:
    with connected(api, "sam", api.acme) as ws:
        number = create_ticket(api, "emma")

        assert ws.receive_json()["type"] == "ticket.changed"
        assert ws.receive_json() == {
            "type": "ai_analysis.changed",
            "ticketNumber": number,
            "status": "PENDING",
        }


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"type": "pong"}, realtime.CLOSE_UNAUTHORIZED),
        ({"type": "auth", "token": "not-a-jwt", "organizationId": None}, 1008),
        ({"type": "subscribe"}, 1008),
    ],
)
def test_first_message_must_be_a_valid_auth(api: Api, message: Any, code: int) -> None:
    with api.client.websocket_connect(WS) as ws:
        ws.send_json(message)
        assert close_code(ws) == code


def test_invalid_json_and_large_messages_are_refused(api: Api) -> None:
    with api.client.websocket_connect(WS) as ws:
        ws.send_text("{")
        assert close_code(ws) == 1008
    with api.client.websocket_connect(WS) as ws:
        ws.send_text("x" * (realtime.MAX_MESSAGE_BYTES + 1))
        assert close_code(ws) == 1008


def test_bad_token_is_refused(api: Api) -> None:
    with api.client.websocket_connect(WS) as ws:
        ws.send_json({"type": "auth", "token": "not-a-jwt", "organizationId": api.acme})
        assert close_code(ws) == realtime.CLOSE_UNAUTHORIZED


def test_expired_token_is_refused(api: Api) -> None:
    with api.client.websocket_connect(WS) as ws:
        ws.send_json(auth(api.acme, "emma", exp=int(time.time()) - 3600))
        assert close_code(ws) == realtime.CLOSE_UNAUTHORIZED


@pytest.mark.parametrize("org", ["globex", "unknown"])
def test_non_members_are_refused(api: Api, org: str) -> None:
    organization = api.globex if org == "globex" else "00000000-0000-0000-0000-00000000dead"
    with api.client.websocket_connect(WS) as ws:
        ws.send_json(auth(organization, "emma"))
        assert close_code(ws) == realtime.CLOSE_FORBIDDEN


def test_auth_must_arrive_in_time(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(realtime, "AUTH_TIMEOUT_SECONDS", 0.2)
    with api.client.websocket_connect(WS) as ws:
        assert close_code(ws) == realtime.CLOSE_AUTH_TIMEOUT


def test_foreign_origin_is_refused(api: Api) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        api.client.websocket_connect(WS, headers={"Origin": "https://evil.example"}),
    ):
        pass


def test_app_origin_is_accepted(api: Api) -> None:
    with api.client.websocket_connect(WS, headers={"Origin": "http://localhost:5173"}) as ws:
        ws.send_json(auth(api.acme, "emma"))
        assert ws.receive_json() == {"type": "ready"}


def test_connections_per_user_are_limited(api: Api) -> None:
    hub(api).max_per_user = 1
    with connected(api, "emma", api.acme), api.client.websocket_connect(WS) as second:
        second.send_json(auth(api.acme, "emma"))
        assert close_code(second) == realtime.CLOSE_TRY_AGAIN_LATER


def test_server_pings(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(realtime, "PING_INTERVAL_SECONDS", 0.1)
    with connected(api, "emma", api.acme) as ws:
        assert ws.receive_json() == {"type": "ping"}
        ws.send_json({"type": "pong"})
        assert ws.receive_json() == {"type": "ping"}


# --- token lifetime -----------------------------------------------------------------------


def test_connection_closes_when_the_token_expires(api: Api) -> None:
    # The validator allows 30 s of clock skew, so this token is still accepted.
    with connected(api, "emma", api.acme, exp=int(time.time()) + 1) as ws:
        assert close_code(ws) == realtime.CLOSE_UNAUTHORIZED


def test_reauth_extends_the_connection(api: Api) -> None:
    with connected(api, "emma", api.acme, exp=int(time.time()) + 1) as ws:
        ws.send_json(auth(api.acme, "emma"))
        time.sleep(1.5)
        number = create_ticket(api, "emma")
        assert ws.receive_json()["ticketNumber"] == number


def test_reauth_as_another_user_is_refused(api: Api) -> None:
    with connected(api, "emma", api.acme) as ws:
        ws.send_json(auth(api.acme, "sam"))
        assert close_code(ws) == realtime.CLOSE_UNAUTHORIZED


def test_reauth_for_another_organization_is_refused(api: Api) -> None:
    with connected(api, "alice", api.acme) as ws:
        ws.send_json(auth(api.globex, "alice"))
        assert close_code(ws) == 1008


# --- who hears what ----------------------------------------------------------------------


def test_employees_do_not_hear_other_peoples_tickets(api: Api) -> None:
    with connected(api, "emma", api.acme) as ws:
        create_ticket(api, "sam")  # sam's own ticket: not for emma
        mine = create_ticket(api, "emma")

        assert ws.receive_json()["ticketNumber"] == mine


def test_other_organizations_hear_nothing(api: Api) -> None:
    with connected(api, "oscar", api.globex) as ws:
        create_ticket(api, "emma")
        response = api.call("POST", "/tickets", "oscar", api.globex, json=TICKET)
        assert response.status_code == 201

        message = ws.receive_json()
        assert message["type"] == "ticket.changed"
        assert message["ticketNumber"] == response.json()["number"]


def test_internal_notes_reach_staff_only(api: Api) -> None:
    number = create_ticket(api, "emma")
    with connected(api, "emma", api.acme) as employee, connected(api, "sam", api.acme) as staff:
        for is_internal in (True, False):
            response = api.call(
                "POST",
                f"/tickets/{number}/comments",
                "sam",
                api.acme,
                json={"body": "Checking the fan.", "isInternal": is_internal},
            )
            assert response.status_code == 201, response.text

        assert staff.receive_json()["isInternal"] is True
        assert staff.receive_json()["isInternal"] is False
        assert employee.receive_json() == {
            "type": "ticket.commented",
            "ticketNumber": number,
            "isInternal": False,
        }


def test_ticket_updates_and_applied_suggestions_are_announced(api: Api) -> None:
    number = create_ticket(api, "emma")
    with connected(api, "emma", api.acme) as ws:
        response = api.call(
            "PATCH", f"/tickets/{number}", "sam", api.acme, json={"priority": "HIGH"}
        )
        assert response.status_code == 200, response.text

        message = ws.receive_json()
        assert message["type"] == "ticket.changed"
        assert message["ticketNumber"] == number


def test_staff_documents_are_not_announced_to_employees(api: Api) -> None:
    with connected(api, "emma", api.acme) as employee, connected(api, "sam", api.acme) as staff:
        staff_doc = upload(api, "STAFF", "staff.txt")
        shared_doc = upload(api, "EVERYONE", "shared.txt")

        assert staff.receive_json() == {
            "type": "knowledge_document.changed",
            "documentId": staff_doc,
            "indexStatus": "PENDING",
        }
        assert staff.receive_json()["documentId"] == shared_doc
        assert employee.receive_json()["documentId"] == shared_doc


def test_hiding_a_document_is_announced_to_employees(api: Api) -> None:
    document_id = upload(api, "EVERYONE")
    with connected(api, "emma", api.acme) as ws:
        response = api.call(
            "PATCH",
            f"/knowledge/documents/{document_id}",
            "alice",
            api.acme,
            json={"visibility": "STAFF"},
        )
        assert response.status_code == 200, response.text
        response = api.call("DELETE", f"/knowledge/documents/{document_id}", "alice", api.acme)
        assert response.status_code == 204

        assert ws.receive_json() == {
            "type": "knowledge_document.changed",
            "documentId": document_id,
            "indexStatus": "PENDING",
        }
        # Deleted while STAFF only: not for emma. Her next event proves it.
        mine = create_ticket(api, "emma")
        assert ws.receive_json()["ticketNumber"] == mine


# --- membership changes ------------------------------------------------------------------


def test_removed_members_are_disconnected(api: Api) -> None:
    membership_id = api.members("alice", api.acme)["emma"]["membershipId"]
    with connected(api, "emma", api.acme) as ws:
        response = api.call("DELETE", f"/organization/members/{membership_id}", "alice", api.acme)
        assert response.status_code == 204

        assert close_code(ws) == realtime.CLOSE_FORBIDDEN


def test_promoted_members_start_hearing_staff_events(api: Api) -> None:
    membership_id = api.members("alice", api.acme)["emma"]["membershipId"]
    with connected(api, "emma", api.acme) as ws:
        response = api.call(
            "PATCH",
            f"/organization/members/{membership_id}",
            "alice",
            api.acme,
            json={"role": "SUPPORT_AGENT"},
        )
        assert response.status_code == 200

        assert ws.receive_json() == {"type": "membership.changed"}
        number = create_ticket(api, "sam")  # someone else's ticket: staff hear it
        assert ws.receive_json()["ticketNumber"] == number


# --- logging ------------------------------------------------------------------------------


def test_tokens_are_never_logged(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    secret = token("emma")
    with api.client.websocket_connect(WS) as ws:
        ws.send_json({"type": "auth", "token": secret, "organizationId": api.acme})
        assert ws.receive_json() == {"type": "ready"}

    messages = [r.getMessage() for r in caplog.records]
    assert "realtime connected" in messages
    assert "realtime closed" in messages
    for record in caplog.records:
        assert secret not in f"{record.getMessage()} {record.__dict__}"
