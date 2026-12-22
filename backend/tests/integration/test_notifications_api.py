"""Notifications: who gets them, visibility, reading, tenant isolation, events."""

from typing import Any

import pytest

from app.modules.realtime.events import EventType
from tests.integration.api_helpers import Api, error_code

pytestmark = pytest.mark.integration

TICKET = {"title": "Printer jams on page two", "description": "Every time since Monday."}


def create(api: Api, user: str = "emma") -> int:
    response = api.call("POST", "/tickets", user, api.acme, json=TICKET)
    assert response.status_code == 201, response.text
    return int(response.json()["number"])


def patch(api: Api, number: int, user: str, **body: Any) -> None:
    response = api.call("PATCH", f"/tickets/{number}", user, api.acme, json=body)
    assert response.status_code == 200, response.text


def comment(api: Api, number: int, user: str, *, internal: bool = False) -> None:
    response = api.call(
        "POST",
        f"/tickets/{number}/comments",
        user,
        api.acme,
        json={"body": "Any news?", "isInternal": internal},
    )
    assert response.status_code == 201, response.text


def inbox(api: Api, user: str, org: str | None = None, **params: Any) -> dict[str, Any]:
    response = api.call("GET", "/notifications", user, org or api.acme, params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def kinds(api: Api, user: str) -> list[str]:
    return [item["kind"] for item in inbox(api, user)["items"]]


def assign_to_sam_and_start(api: Api, number: int) -> None:
    patch(api, number, "sam", assigneeId=user_id(api, "sam"), status="IN_PROGRESS")


def user_id(api: Api, name: str) -> str:
    return str(api.members("alice", api.acme)[name]["userId"])


# --- who is notified --------------------------------------------------------------------


def test_staff_status_change_notifies_the_requester(api: Api) -> None:
    number = create(api)

    assign_to_sam_and_start(api, number)  # sam assigns himself: no assignment notice

    body = inbox(api, "emma")
    assert body["total"] == 1
    assert body["unreadCount"] == 1
    [item] = body["items"]
    assert item["kind"] == "ticket.status_changed"
    assert item["ticketNumber"] == number
    assert item["ticketTitle"] == TICKET["title"]
    assert item["actor"]["username"] == "sam"
    assert item["data"] == {"from": "OPEN", "to": "IN_PROGRESS"}
    assert item["readAt"] is None
    assert inbox(api, "sam")["total"] == 0


def test_assignment_by_someone_else_notifies_the_assignee(api: Api) -> None:
    number = create(api)

    patch(api, number, "alice", assigneeId=user_id(api, "sam"))

    assert kinds(api, "sam") == ["ticket.assigned"]
    assert kinds(api, "alice") == []
    assert kinds(api, "emma") == []


def test_comments_reach_the_other_side_only(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)

    comment(api, number, "sam")
    comment(api, number, "emma")

    assert kinds(api, "emma") == ["ticket.commented", "ticket.status_changed"]
    assert kinds(api, "sam") == ["ticket.commented"]
    assert inbox(api, "sam")["items"][0]["data"] == {"isInternal": False}


def test_internal_notes_never_reach_the_requester(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)

    comment(api, number, "alice", internal=True)

    assert kinds(api, "sam") == ["ticket.commented"]
    assert inbox(api, "sam")["items"][0]["data"] == {"isInternal": True}
    assert kinds(api, "emma") == ["ticket.status_changed"]


def test_requester_reply_that_restarts_work_is_one_notification(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)
    patch(api, number, "sam", status="WAITING_FOR_EMPLOYEE")

    comment(api, number, "emma")  # moves it back to IN_PROGRESS

    assert kinds(api, "sam") == ["ticket.commented"]


def test_requester_status_change_notifies_the_assignee(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)
    patch(api, number, "sam", status="RESOLVED")

    patch(api, number, "emma", status="CLOSED")

    [item] = inbox(api, "sam")["items"]
    assert item["kind"] == "ticket.status_changed"
    assert item["data"] == {"from": "RESOLVED", "to": "CLOSED"}
    assert item["actor"]["username"] == "emma"


def test_field_edits_notify_nobody(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)

    patch(api, number, "alice", priority="HIGH", category="HARDWARE")

    assert kinds(api, "sam") == []
    assert kinds(api, "emma") == ["ticket.status_changed"]


def test_former_members_are_not_notified(api: Api) -> None:
    number = create(api)
    membership_id = api.members("alice", api.acme)["emma"]["membershipId"]
    response = api.call("DELETE", f"/organization/members/{membership_id}", "alice", api.acme)
    assert response.status_code == 204

    assign_to_sam_and_start(api, number)
    comment(api, number, "sam")

    assert api.call("GET", "/notifications", "emma", api.acme).status_code == 403


def test_demoted_staff_no_longer_see_notifications_about_others_tickets(api: Api) -> None:
    number = create(api)
    patch(api, number, "alice", assigneeId=user_id(api, "sam"))
    comment(api, number, "alice", internal=True)
    assert inbox(api, "sam")["total"] == 2
    membership_id = api.members("alice", api.acme)["sam"]["membershipId"]
    response = api.call(
        "PATCH",
        f"/organization/members/{membership_id}",
        "alice",
        api.acme,
        json={"role": "EMPLOYEE"},
    )
    assert response.status_code == 200

    body = inbox(api, "sam")
    assert body["total"] == 0
    assert body["unreadCount"] == 0


# --- reading ---------------------------------------------------------------------------------


def test_mark_one_and_all_as_read(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)
    comment(api, number, "sam")
    first, second = inbox(api, "emma")["items"]

    response = api.call("POST", f"/notifications/{first['id']}/read", "emma", api.acme)
    assert response.status_code == 204
    assert api.call("POST", f"/notifications/{first['id']}/read", "emma", api.acme).status_code == (
        204
    )

    body = inbox(api, "emma")
    assert body["unreadCount"] == 1
    assert body["items"][0]["readAt"] is not None
    unread = inbox(api, "emma", unread="true")
    assert [item["id"] for item in unread["items"]] == [second["id"]]
    assert unread["total"] == 1

    assert api.call("POST", "/notifications/read-all", "emma", api.acme).status_code == 204
    assert inbox(api, "emma")["unreadCount"] == 0
    assert inbox(api, "emma", unread="true")["items"] == []


def test_paging(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)
    for _ in range(3):
        comment(api, number, "sam")

    page = inbox(api, "emma", page=2, pageSize=3)

    assert page["total"] == 4
    assert page["page"] == 2
    assert page["pageSize"] == 3
    assert [item["kind"] for item in page["items"]] == ["ticket.status_changed"]


def test_other_users_notifications_are_not_found(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)
    [item] = inbox(api, "emma")["items"]
    path = f"/notifications/{item['id']}/read"

    response = api.call("POST", path, "sam", api.acme)
    assert response.status_code == 404
    assert error_code(response) == "NOTIFICATION_NOT_FOUND"
    assert api.call("POST", path, "oscar", api.globex).status_code == 404
    assert api.call("POST", "/notifications/read-all", "sam", api.acme).status_code == 204
    assert inbox(api, "emma")["unreadCount"] == 1


def test_notifications_belong_to_one_organization(api: Api) -> None:
    number = create(api)
    assign_to_sam_and_start(api, number)

    assert api.call("GET", "/notifications", "oscar", api.acme).status_code == 403
    assert api.call("GET", "/notifications", "emma").status_code == 400
    assert inbox(api, "oscar", api.globex)["total"] == 0


def test_invalid_paging_is_rejected(api: Api) -> None:
    response = api.call("GET", "/notifications", "emma", api.acme, params={"pageSize": 101})
    assert response.status_code == 422


# --- realtime ------------------------------------------------------------------------------


def test_each_notification_is_announced_to_its_recipient_only(api: Api) -> None:
    number = create(api)
    api.events.published.clear()

    assign_to_sam_and_start(api, number)

    [notice] = [e for e in api.events.published if e.type is EventType.NOTIFICATION_CREATED]
    [item] = inbox(api, "emma")["items"]
    assert notice.payload == {"notificationId": item["id"]}
    emma_id = user_id(api, "emma")
    assert {str(u) for u in notice.audience.user_ids} == {emma_id}
    assert not notice.audience.staff and not notice.audience.everyone
