"""Who is notified about a ticket change (pure rules)."""

import uuid

from app.modules.notifications.models import NotificationKind
from app.modules.notifications.rules import Planned, for_assignment, for_comment, for_status
from app.modules.tickets.enums import TicketStatus

REQUESTER = uuid.UUID("00000000-0000-0000-0000-000000000001")
AGENT = uuid.UUID("00000000-0000-0000-0000-000000000002")
OTHER_AGENT = uuid.UUID("00000000-0000-0000-0000-000000000003")

OPEN, IN_PROGRESS, RESOLVED = TicketStatus.OPEN, TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED


def test_new_assignee_is_told_unless_they_took_it_themselves() -> None:
    assert for_assignment(OTHER_AGENT, None, AGENT) == [
        Planned(AGENT, NotificationKind.TICKET_ASSIGNED)
    ]
    assert for_assignment(AGENT, None, AGENT) == []
    assert for_assignment(OTHER_AGENT, AGENT, AGENT) == []
    assert for_assignment(OTHER_AGENT, AGENT, None) == []


def test_staff_status_change_tells_the_requester() -> None:
    planned = for_status(
        AGENT,
        actor_is_staff=True,
        requester_id=REQUESTER,
        assignee_id=AGENT,
        before=IN_PROGRESS,
        after=RESOLVED,
    )

    assert planned == [
        Planned(
            REQUESTER,
            NotificationKind.TICKET_STATUS_CHANGED,
            {"from": "IN_PROGRESS", "to": "RESOLVED"},
        )
    ]


def test_requester_status_change_tells_the_assignee() -> None:
    planned = for_status(
        REQUESTER,
        actor_is_staff=False,
        requester_id=REQUESTER,
        assignee_id=AGENT,
        before=RESOLVED,
        after=IN_PROGRESS,
    )

    assert [p.user_id for p in planned] == [AGENT]


def test_no_status_notification_without_a_recipient_or_change() -> None:
    unassigned = for_status(
        REQUESTER,
        actor_is_staff=False,
        requester_id=REQUESTER,
        assignee_id=None,
        before=OPEN,
        after=RESOLVED,
    )
    unchanged = for_status(
        AGENT,
        actor_is_staff=True,
        requester_id=REQUESTER,
        assignee_id=None,
        before=OPEN,
        after=OPEN,
    )
    assert unassigned == []
    assert unchanged == []
    # Staff who raised their own ticket: nobody else to tell.
    assert (
        for_status(
            REQUESTER,
            actor_is_staff=True,
            requester_id=REQUESTER,
            assignee_id=AGENT,
            before=OPEN,
            after=RESOLVED,
        )
        == []
    )


def test_public_comments_reach_requester_and_assignee_but_not_the_author() -> None:
    by_agent = for_comment(AGENT, requester_id=REQUESTER, assignee_id=AGENT, is_internal=False)
    by_other = for_comment(
        OTHER_AGENT, requester_id=REQUESTER, assignee_id=AGENT, is_internal=False
    )

    assert [p.user_id for p in by_agent] == [REQUESTER]
    assert [p.user_id for p in by_other] == [REQUESTER, AGENT]
    assert by_other[0].data == {"isInternal": False}


def test_internal_notes_reach_only_the_assignee() -> None:
    planned = for_comment(OTHER_AGENT, requester_id=REQUESTER, assignee_id=AGENT, is_internal=True)

    assert planned == [Planned(AGENT, NotificationKind.TICKET_COMMENTED, {"isInternal": True})]
    assert for_comment(AGENT, requester_id=REQUESTER, assignee_id=AGENT, is_internal=True) == []
    assert (
        for_comment(OTHER_AGENT, requester_id=REQUESTER, assignee_id=None, is_internal=True) == []
    )
