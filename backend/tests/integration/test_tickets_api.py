"""Ticket and comment endpoints against the test database.

Acme: alice ORG_ADMIN, sam SUPPORT_AGENT, emma EMPLOYEE (+ nobody EMPLOYEE where
needed). Globex: oscar ORG_ADMIN. See api_helpers.py.
"""

import asyncio
import uuid
from typing import Any

import pytest
from httpx import Response

from app.infrastructure.database import Database
from app.modules.tickets import service
from tests.integration.api_helpers import Api, error_code

pytestmark = pytest.mark.integration

NEW_TICKET = {"title": "VPN keeps dropping", "description": "Every 10 minutes since Monday."}


def create(api: Api, user: str, org: str | None = None, **fields: Any) -> dict[str, Any]:
    response = api.call("POST", "/tickets", user, org or api.acme, json={**NEW_TICKET, **fields})
    assert response.status_code == 201, response.text
    return dict(response.json())


def patch(api: Api, user: str, number: int, org: str | None = None, **fields: Any) -> Response:
    return api.call("PATCH", f"/tickets/{number}", user, org or api.acme, json=fields)


def user_id(api: Api, user: str) -> str:
    return str(api.call("GET", "/me", user).json()["id"])


def add_employee(api: Api, name: str) -> None:
    response = api.call(
        "POST",
        "/organization/members",
        "alice",
        api.acme,
        json={"email": f"{name}@example.test", "role": "EMPLOYEE"},
    )
    assert response.status_code == 201, response.text


def numbers(response: Response) -> list[int]:
    assert response.status_code == 200, response.text
    return [item["number"] for item in response.json()["items"]]


# --- create --------------------------------------------------------------------------


def test_employee_creates_a_ticket(api: Api) -> None:
    ticket = create(api, "emma", category="NETWORK", affectedService="  VPN  ")

    assert ticket["number"] == 1
    assert ticket["status"] == "OPEN"
    assert ticket["priority"] == "MEDIUM"
    assert ticket["category"] == "NETWORK"
    assert ticket["affectedService"] == "VPN"
    assert ticket["requester"] == {
        "id": user_id(api, "emma"),
        "username": "emma",
        "email": "emma@example.test",
    }
    assert ticket["assignee"] is None
    assert ticket["resolvedAt"] is None
    assert ticket["closedAt"] is None
    assert ticket["availableTransitions"] == ["CLOSED"]
    assert set(ticket) == {
        "id",
        "number",
        "title",
        "description",
        "category",
        "affectedService",
        "priority",
        "status",
        "requester",
        "assignee",
        "createdAt",
        "updatedAt",
        "resolvedAt",
        "closedAt",
        "availableTransitions",
        "sla",
        "incident",
    }


def test_numbers_are_per_organization(api: Api) -> None:
    assert [create(api, "emma")["number"] for _ in range(3)] == [1, 2, 3]
    assert create(api, "oscar", api.globex)["number"] == 1
    assert create(api, "sam")["number"] == 4


def test_only_staff_set_priority(api: Api) -> None:
    response = api.call(
        "POST", "/tickets", "emma", api.acme, json={**NEW_TICKET, "priority": "HIGH"}
    )
    assert response.status_code == 403
    assert create(api, "sam", priority="CRITICAL")["priority"] == "CRITICAL"


@pytest.mark.parametrize(
    "body",
    [
        {"title": "   ", "description": "x"},
        {"title": "x" * 201, "description": "x"},
        {"title": "x", "description": ""},
        {"title": "x", "description": "x" * 10_001},
        {"title": "x", "description": "x", "category": "PRINTERS"},
        {"title": "x", "description": "x", "status": "CLOSED"},
        {"title": "x", "description": "x", "requesterId": str(uuid.uuid4())},
        {"description": "x"},
    ],
)
def test_create_validation(api: Api, body: dict[str, Any]) -> None:
    response = api.call("POST", "/tickets", "emma", api.acme, json=body)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


def test_tenant_header_is_required(api: Api) -> None:
    response = api.call("POST", "/tickets", "emma", None, json=NEW_TICKET)
    assert (response.status_code, error_code(response)) == (400, "ORGANIZATION_REQUIRED")


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_non_members_are_refused(api: Api, method: str) -> None:
    kwargs = {"json": NEW_TICKET} if method == "POST" else {}
    assert api.call(method, "/tickets", "oscar", api.acme, **kwargs).status_code == 403
    assert api.call(method, "/tickets", "nobody", api.acme, **kwargs).status_code == 403


def test_concurrent_creates_get_distinct_numbers(api: Api, migrated_database_url: str) -> None:
    viewer = service.Viewer(
        organization_id=uuid.UUID(api.acme),
        user_id=uuid.UUID(user_id(api, "emma")),
        can_read_all=False,
        can_manage=False,
        can_comment_internal=False,
    )

    async def one() -> int:
        database = Database(migrated_database_url)
        try:
            async with database.session() as session:
                view = await service.create_ticket(
                    session,
                    viewer,
                    title="Same time",
                    description="Concurrent",
                    category=None,
                    affected_service=None,
                    priority=None,
                )
                await asyncio.sleep(0.2)  # hold the organization lock a moment
                return view.ticket.number
        finally:
            await database.close()

    async def both() -> list[int]:
        return list(await asyncio.gather(one(), one(), one()))

    assert sorted(asyncio.run(both())) == [1, 2, 3]


# --- read ----------------------------------------------------------------------------


def test_employees_see_only_their_own_tickets(api: Api) -> None:
    add_employee(api, "nobody")
    create(api, "emma")
    create(api, "nobody")
    create(api, "sam")

    assert numbers(api.call("GET", "/tickets", "emma", api.acme)) == [1]
    assert numbers(api.call("GET", "/tickets", "nobody", api.acme)) == [2]
    for number in (2, 3):
        response = api.call("GET", f"/tickets/{number}", "emma", api.acme)
        assert (response.status_code, error_code(response)) == (404, "TICKET_NOT_FOUND")
    # Filters cannot widen what an employee sees.
    assert numbers(api.call("GET", "/tickets?assignee=none", "emma", api.acme)) == [1]


@pytest.mark.parametrize("staff", ["alice", "sam"])
def test_staff_see_every_ticket(api: Api, staff: str) -> None:
    create(api, "emma")
    create(api, "sam")
    assert numbers(api.call("GET", "/tickets", staff, api.acme)) == [2, 1]
    response = api.call("GET", "/tickets/1", staff, api.acme)
    assert response.status_code == 200
    assert response.json()["availableTransitions"] == ["WAITING_FOR_EMPLOYEE", "RESOLVED", "CLOSED"]


def test_tickets_are_isolated_between_organizations(api: Api) -> None:
    create(api, "emma", title="Acme secret")
    create(api, "oscar", api.globex, title="Globex issue")

    # Oscar reads #1 in his own organization: Globex's ticket, never Acme's.
    response = api.call("GET", "/tickets/1", "oscar", api.globex)
    assert response.json()["title"] == "Globex issue"
    assert [
        t["title"] for t in api.call("GET", "/tickets", "oscar", api.globex).json()["items"]
    ] == ["Globex issue"]
    # Naming Acme in the header does not help a non-member.
    for method, path in (
        ("GET", "/tickets/1"),
        ("PATCH", "/tickets/1"),
        ("GET", "/tickets/1/comments"),
        ("POST", "/tickets/1/comments"),
    ):
        body = {"body": "hi"} if method == "POST" else ({} if method == "PATCH" else None)
        kwargs = {"json": body} if body is not None else {}
        assert api.call(method, path, "oscar", api.acme, **kwargs).status_code == 403
    # Changing Globex #1 leaves Acme #1 alone.
    assert patch(api, "oscar", 1, api.globex, title="Renamed").status_code == 200
    assert api.call("GET", "/tickets/1", "alice", api.acme).json()["title"] == "Acme secret"


def test_list_filters_sort_and_pagination(api: Api) -> None:
    sam = user_id(api, "sam")
    create(api, "emma", priority=None)  # 1 MEDIUM
    create(api, "sam", priority="CRITICAL", category="ACCESS")  # 2
    create(api, "sam", priority="LOW")  # 3
    assert patch(api, "alice", 2, assigneeId=sam, status="IN_PROGRESS").status_code == 200

    def listed(query: str, user: str = "alice") -> list[int]:
        return numbers(api.call("GET", f"/tickets{query}", user, api.acme))

    assert listed("") == [3, 2, 1]
    assert listed("?sort=number") == [1, 2, 3]
    assert listed("?sort=-priority") == [2, 1, 3]
    assert listed("?sort=priority") == [3, 1, 2]
    assert listed("?status=IN_PROGRESS") == [2]
    assert listed("?status=OPEN&status=IN_PROGRESS&sort=number") == [1, 2, 3]
    assert listed("?priority=LOW&priority=CRITICAL") == [3, 2]
    assert listed("?category=ACCESS") == [2]
    assert listed("?assignee=me", "sam") == [2]
    assert listed(f"?assignee={sam}") == [2]
    assert listed("?assignee=none") == [3, 1]
    assert listed("?requester=me", "sam") == [3, 2]

    page = api.call("GET", "/tickets?pageSize=2&page=2", "alice", api.acme).json()
    assert (
        [i["number"] for i in page["items"]],
        page["total"],
        page["page"],
        page["pageSize"],
    ) == (
        [1],
        3,
        2,
        2,
    )


@pytest.mark.parametrize(
    "query",
    [
        "?assignee=someone",
        "?requester=sam",
        "?status=DONE",
        "?sort=title",
        "?pageSize=101",
        "?page=0",
    ],
)
def test_invalid_list_parameters(api: Api, query: str) -> None:
    response = api.call("GET", f"/tickets{query}", "alice", api.acme)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize("number", ["0", "-1", "2147483648", "abc"])
def test_invalid_ticket_number(api: Api, number: str) -> None:
    assert api.call("GET", f"/tickets/{number}", "alice", api.acme).status_code == 422


def test_unknown_ticket_is_not_found(api: Api) -> None:
    response = api.call("GET", "/tickets/99", "alice", api.acme)
    assert (response.status_code, error_code(response)) == (404, "TICKET_NOT_FOUND")


# --- update by staff ------------------------------------------------------------------


def test_staff_assign_and_start_in_one_change(api: Api) -> None:
    create(api, "emma")
    response = patch(api, "sam", 1, assigneeId=user_id(api, "sam"), status="IN_PROGRESS")
    assert response.status_code == 200, response.text
    ticket = response.json()
    assert ticket["status"] == "IN_PROGRESS"
    assert ticket["assignee"]["username"] == "sam"
    assert ticket["availableTransitions"] == ["OPEN", "WAITING_FOR_EMPLOYEE", "RESOLVED"]


def test_staff_edit_fields_and_clear_nullable_ones(api: Api) -> None:
    create(api, "emma", category="EMAIL", affectedService="Outlook")
    response = patch(
        api, "alice", 1, title="New title", priority="HIGH", category=None, affectedService=None
    )
    assert response.status_code == 200, response.text
    ticket = response.json()
    assert (ticket["title"], ticket["priority"], ticket["category"], ticket["affectedService"]) == (
        "New title",
        "HIGH",
        None,
        None,
    )
    assert ticket["updatedAt"] >= ticket["createdAt"]


def test_empty_patch_changes_nothing(api: Api) -> None:
    before = create(api, "emma")
    after = patch(api, "alice", 1).json()
    assert {k: after[k] for k in ("title", "status", "priority")} == {
        k: before[k] for k in ("title", "status", "priority")
    }


def test_in_progress_needs_an_assignee(api: Api) -> None:
    create(api, "emma")
    response = patch(api, "sam", 1, status="IN_PROGRESS")
    assert (response.status_code, error_code(response)) == (409, "ASSIGNEE_REQUIRED")

    assert (
        patch(api, "sam", 1, assigneeId=user_id(api, "sam"), status="IN_PROGRESS").status_code
        == 200
    )
    response = patch(api, "sam", 1, assigneeId=None)
    assert (response.status_code, error_code(response)) == (409, "ASSIGNEE_REQUIRED")
    # Unassigning while sending it back to the queue is fine.
    assert patch(api, "sam", 1, assigneeId=None, status="OPEN").json()["assignee"] is None


@pytest.mark.parametrize("assignee", ["emma", "oscar", "random"])
def test_assignee_must_be_staff_of_this_organization(api: Api, assignee: str) -> None:
    create(api, "emma")
    target = str(uuid.uuid4()) if assignee == "random" else user_id(api, assignee)
    response = patch(api, "alice", 1, assigneeId=target)
    assert (response.status_code, error_code(response)) == (422, "INVALID_ASSIGNEE")


def test_invalid_transition(api: Api) -> None:
    create(api, "emma")
    response = patch(api, "alice", 1, status="OPEN")
    assert (response.status_code, error_code(response)) == (409, "INVALID_TRANSITION")


def test_resolve_and_close_set_timestamps(api: Api) -> None:
    create(api, "emma")
    resolved = patch(api, "sam", 1, status="RESOLVED").json()
    assert resolved["resolvedAt"] is not None
    closed = patch(api, "sam", 1, status="CLOSED").json()
    assert (closed["resolvedAt"], closed["availableTransitions"]) == (resolved["resolvedAt"], [])
    assert closed["closedAt"] is not None


def test_closed_tickets_cannot_be_edited(api: Api) -> None:
    create(api, "emma")
    assert patch(api, "sam", 1, status="CLOSED").status_code == 200
    response = patch(api, "sam", 1, title="Too late")
    assert (response.status_code, error_code(response)) == (409, "TICKET_CLOSED")
    response = patch(api, "sam", 1, status="OPEN")
    assert (response.status_code, error_code(response)) == (409, "INVALID_TRANSITION")


@pytest.mark.parametrize(
    "body",
    [
        {"title": None},
        {"description": None},
        {"priority": None},
        {"status": None},
        {"status": "DONE"},
        {"assigneeId": "not-a-uuid"},
        {"number": 7},
    ],
)
def test_update_validation(api: Api, body: dict[str, Any]) -> None:
    create(api, "emma")
    response = api.call("PATCH", "/tickets/1", "alice", api.acme, json=body)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


# --- update by the requester ------------------------------------------------------------


def test_requester_edits_text_only_while_open(api: Api) -> None:
    create(api, "emma")
    response = patch(api, "emma", 1, title="VPN drops every 10 min", description="Since Monday.")
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "VPN drops every 10 min"

    assert (
        patch(api, "sam", 1, assigneeId=user_id(api, "sam"), status="IN_PROGRESS").status_code
        == 200
    )
    response = patch(api, "emma", 1, title="Again")
    assert (response.status_code, error_code(response)) == (409, "TICKET_NOT_EDITABLE")


@pytest.mark.parametrize(
    "body",
    [
        {"priority": "HIGH"},
        {"category": "NETWORK"},
        {"affectedService": "VPN"},
        {"assigneeId": None},
        {"status": "RESOLVED"},
        {"status": "IN_PROGRESS"},
    ],
)
def test_requester_cannot_do_staff_changes(api: Api, body: dict[str, Any]) -> None:
    create(api, "emma")
    assert patch(api, "emma", 1, **body).status_code == 403


def test_requester_withdraws_an_open_ticket(api: Api) -> None:
    create(api, "emma")
    ticket = patch(api, "emma", 1, status="CLOSED").json()
    assert (ticket["status"], ticket["resolvedAt"]) == ("CLOSED", None)
    assert ticket["closedAt"] is not None


def test_requester_reopens_or_accepts_a_fix(api: Api) -> None:
    create(api, "emma")
    sam = user_id(api, "sam")
    assert patch(api, "sam", 1, assigneeId=sam, status="RESOLVED").status_code == 200
    assert api.call("GET", "/tickets/1", "emma", api.acme).json()["availableTransitions"] == [
        "IN_PROGRESS",
        "CLOSED",
    ]

    reopened = patch(api, "emma", 1, status="IN_PROGRESS").json()
    assert (reopened["status"], reopened["resolvedAt"]) == ("IN_PROGRESS", None)

    assert patch(api, "sam", 1, status="RESOLVED").status_code == 200
    assert patch(api, "emma", 1, status="CLOSED").json()["status"] == "CLOSED"


def test_other_employees_cannot_touch_a_ticket(api: Api) -> None:
    add_employee(api, "nobody")
    create(api, "emma")
    for method, path, body in (
        ("PATCH", "/tickets/1", {"title": "Mine now"}),
        ("GET", "/tickets/1/comments", None),
        ("POST", "/tickets/1/comments", {"body": "hi"}),
    ):
        kwargs = {"json": body} if body is not None else {}
        response = api.call(method, path, "nobody", api.acme, **kwargs)
        assert (response.status_code, error_code(response)) == (404, "TICKET_NOT_FOUND")


# --- comments -------------------------------------------------------------------------


def comment(api: Api, user: str, number: int = 1, **body: Any) -> Response:
    return api.call("POST", f"/tickets/{number}/comments", user, api.acme, json=body)


def comment_bodies(api: Api, user: str, number: int = 1) -> list[str]:
    response = api.call("GET", f"/tickets/{number}/comments", user, api.acme)
    assert response.status_code == 200, response.text
    return [c["body"] for c in response.json()["items"]]


def test_internal_notes_are_hidden_from_employees(api: Api) -> None:
    create(api, "emma")
    public = comment(api, "sam", body="  Can you restart?  ")
    assert public.status_code == 201, public.text
    assert public.json()["body"] == "Can you restart?"
    assert public.json()["author"]["username"] == "sam"
    assert set(public.json()) == {"id", "author", "body", "isInternal", "createdAt"}
    assert comment(api, "sam", body="Known VPN bug", isInternal=True).status_code == 201
    assert comment(api, "emma", body="Restarted, still broken").status_code == 201

    assert comment_bodies(api, "emma") == ["Can you restart?", "Restarted, still broken"]
    assert comment_bodies(api, "alice") == [
        "Can you restart?",
        "Known VPN bug",
        "Restarted, still broken",
    ]
    page = api.call("GET", "/tickets/1/comments?pageSize=1&page=2", "emma", api.acme).json()
    assert (page["total"], [c["body"] for c in page["items"]]) == (2, ["Restarted, still broken"])


def test_employees_cannot_write_internal_notes(api: Api) -> None:
    create(api, "emma")
    assert comment(api, "emma", body="secret", isInternal=True).status_code == 403


@pytest.mark.parametrize(
    "body", [{"body": "  "}, {"body": "x" * 10_001}, {}, {"body": "x", "x": 1}]
)
def test_comment_validation(api: Api, body: dict[str, Any]) -> None:
    create(api, "emma")
    response = api.call("POST", "/tickets/1/comments", "emma", api.acme, json=body)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


def test_closed_tickets_take_no_comments(api: Api) -> None:
    create(api, "emma")
    assert patch(api, "emma", 1, status="CLOSED").status_code == 200
    response = comment(api, "sam", body="late")
    assert (response.status_code, error_code(response)) == (409, "TICKET_CLOSED")


@pytest.mark.parametrize(("assigned", "expected"), [(True, "IN_PROGRESS"), (False, "OPEN")])
def test_requester_reply_sends_a_waiting_ticket_back(
    api: Api, assigned: bool, expected: str
) -> None:
    create(api, "emma")
    change: dict[str, Any] = {"status": "WAITING_FOR_EMPLOYEE"}
    if assigned:
        change["assigneeId"] = user_id(api, "sam")
    assert patch(api, "sam", 1, **change).status_code == 200

    # Staff comments and internal notes do not move it.
    assert comment(api, "sam", body="Any news?").status_code == 201
    assert comment(api, "sam", body="note", isInternal=True).status_code == 201
    assert api.call("GET", "/tickets/1", "sam", api.acme).json()["status"] == "WAITING_FOR_EMPLOYEE"

    assert comment(api, "emma", body="Here is the log").status_code == 201
    assert api.call("GET", "/tickets/1", "sam", api.acme).json()["status"] == expected
