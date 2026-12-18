"""Ticket status rules (pure functions, no database)."""

import itertools
from datetime import UTC, datetime

import pytest

from app.core.errors import ConflictError, ForbiddenError
from app.modules.tickets.enums import TicketStatus
from app.modules.tickets.workflow import (
    REQUESTER_TRANSITIONS,
    TRANSITIONS,
    Actor,
    TicketState,
    apply_transition,
    available_transitions,
)

OPEN = TicketStatus.OPEN
IN_PROGRESS = TicketStatus.IN_PROGRESS
WAITING = TicketStatus.WAITING_FOR_EMPLOYEE
RESOLVED = TicketStatus.RESOLVED
CLOSED = TicketStatus.CLOSED

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
EARLIER = datetime(2026, 12, 17, 9, 30, tzinfo=UTC)

# The agreed table, written out independently of the implementation.
EXPECTED_VALID = {
    (OPEN, IN_PROGRESS),
    (OPEN, WAITING),
    (OPEN, RESOLVED),
    (OPEN, CLOSED),
    (IN_PROGRESS, OPEN),
    (IN_PROGRESS, WAITING),
    (IN_PROGRESS, RESOLVED),
    (WAITING, IN_PROGRESS),
    (WAITING, RESOLVED),
    (RESOLVED, CLOSED),
    (RESOLVED, IN_PROGRESS),
}
EXPECTED_REQUESTER = {
    (RESOLVED, CLOSED),
    (RESOLVED, IN_PROGRESS),
    (OPEN, CLOSED),
    (WAITING, IN_PROGRESS),
}
ALL_PAIRS = list(itertools.product(TicketStatus, TicketStatus))


def state(status: TicketStatus, *, assigned: bool = True, **timestamps: datetime) -> TicketState:
    return TicketState(status=status, has_assignee=assigned, **timestamps)


# --- the table -------------------------------------------------------------------


def test_table_matches_the_agreed_design() -> None:
    assert set(TRANSITIONS) == set(TicketStatus)
    actual = {(current, target) for current, targets in TRANSITIONS.items() for target in targets}
    assert actual == EXPECTED_VALID
    assert REQUESTER_TRANSITIONS == EXPECTED_REQUESTER
    assert EXPECTED_REQUESTER <= EXPECTED_VALID


@pytest.mark.parametrize(("current", "target"), ALL_PAIRS)
@pytest.mark.parametrize("actor", list(Actor))
def test_every_move_for_every_actor(
    current: TicketStatus, target: TicketStatus, actor: Actor
) -> None:
    ticket = state(current)

    if (current, target) not in EXPECTED_VALID:
        with pytest.raises(ConflictError) as error:
            apply_transition(ticket, target, actor, now=NOW)
        assert error.value.code == "INVALID_TRANSITION"
    elif actor is Actor.REQUESTER and (current, target) not in EXPECTED_REQUESTER:
        with pytest.raises(ForbiddenError):
            apply_transition(ticket, target, actor, now=NOW)
    else:
        assert apply_transition(ticket, target, actor, now=NOW).status is target


@pytest.mark.parametrize("status", list(TicketStatus))
def test_same_status_is_not_a_move(status: TicketStatus) -> None:
    with pytest.raises(ConflictError) as error:
        apply_transition(state(status), status, Actor.STAFF, now=NOW)
    assert error.value.code == "INVALID_TRANSITION"


def test_closed_is_final() -> None:
    assert available_transitions(state(CLOSED), Actor.STAFF) == frozenset()
    assert available_transitions(state(CLOSED), Actor.REQUESTER) == frozenset()


def test_error_message_names_both_statuses() -> None:
    with pytest.raises(ConflictError) as error:
        apply_transition(state(CLOSED), OPEN, Actor.STAFF, now=NOW)
    assert "CLOSED" in error.value.message
    assert "OPEN" in error.value.message


# --- assignee ----------------------------------------------------------------------


@pytest.mark.parametrize("current", [OPEN, WAITING, RESOLVED])
def test_staff_needs_an_assignee_for_in_progress(current: TicketStatus) -> None:
    with pytest.raises(ConflictError) as error:
        apply_transition(state(current, assigned=False), IN_PROGRESS, Actor.STAFF, now=NOW)
    assert error.value.code == "ASSIGNEE_REQUIRED"


@pytest.mark.parametrize("current", [WAITING, RESOLVED])
def test_requester_sends_an_unassigned_ticket_back_to_the_queue(current: TicketStatus) -> None:
    result = apply_transition(
        state(current, assigned=False, resolved_at=EARLIER),
        IN_PROGRESS,
        Actor.REQUESTER,
        now=NOW,
    )
    assert result.status is OPEN
    assert result.resolved_at is None if current is RESOLVED else result.resolved_at == EARLIER


def test_assignee_is_not_needed_for_other_moves() -> None:
    unassigned = state(OPEN, assigned=False)
    for target in (WAITING, RESOLVED, CLOSED):
        assert apply_transition(unassigned, target, Actor.STAFF, now=NOW).status is target


# --- timestamps --------------------------------------------------------------------


@pytest.mark.parametrize("current", [OPEN, IN_PROGRESS, WAITING])
def test_resolving_sets_resolved_at(current: TicketStatus) -> None:
    result = apply_transition(state(current), RESOLVED, Actor.STAFF, now=NOW)
    assert result.resolved_at == NOW
    assert result.closed_at is None


@pytest.mark.parametrize("actor", list(Actor))
def test_reopening_clears_resolved_at(actor: Actor) -> None:
    result = apply_transition(state(RESOLVED, resolved_at=EARLIER), IN_PROGRESS, actor, now=NOW)
    assert result.status is IN_PROGRESS
    assert result.resolved_at is None


@pytest.mark.parametrize("actor", list(Actor))
def test_closing_a_resolved_ticket_keeps_resolved_at(actor: Actor) -> None:
    result = apply_transition(state(RESOLVED, resolved_at=EARLIER), CLOSED, actor, now=NOW)
    assert result.resolved_at == EARLIER
    assert result.closed_at == NOW


def test_withdrawing_sets_only_closed_at() -> None:
    result = apply_transition(state(OPEN, assigned=False), CLOSED, Actor.REQUESTER, now=NOW)
    assert result.resolved_at is None
    assert result.closed_at == NOW


def test_other_moves_keep_timestamps() -> None:
    result = apply_transition(state(OPEN), IN_PROGRESS, Actor.STAFF, now=NOW)
    assert result.resolved_at is None
    assert result.closed_at is None


def test_does_not_modify_the_input() -> None:
    ticket = state(RESOLVED, resolved_at=EARLIER)
    apply_transition(ticket, IN_PROGRESS, Actor.STAFF, now=NOW)
    assert ticket == state(RESOLVED, resolved_at=EARLIER)


# --- available transitions (for the UI) --------------------------------------------


def test_available_transitions_for_staff() -> None:
    assert available_transitions(state(OPEN), Actor.STAFF) == {
        IN_PROGRESS,
        WAITING,
        RESOLVED,
        CLOSED,
    }
    assert available_transitions(state(OPEN, assigned=False), Actor.STAFF) == {
        WAITING,
        RESOLVED,
        CLOSED,
    }


def test_available_transitions_for_requester() -> None:
    assert available_transitions(state(OPEN), Actor.REQUESTER) == {CLOSED}
    assert available_transitions(state(IN_PROGRESS), Actor.REQUESTER) == frozenset()
    assert available_transitions(state(WAITING), Actor.REQUESTER) == {IN_PROGRESS}
    assert available_transitions(state(RESOLVED), Actor.REQUESTER) == {CLOSED, IN_PROGRESS}
    # Unassigned: the move is still offered; it lands in the OPEN queue.
    assert available_transitions(state(WAITING, assigned=False), Actor.REQUESTER) == {IN_PROGRESS}


@pytest.mark.parametrize("status", list(TicketStatus))
@pytest.mark.parametrize("assigned", [True, False])
@pytest.mark.parametrize("actor", list(Actor))
def test_available_transitions_all_succeed(
    status: TicketStatus, assigned: bool, actor: Actor
) -> None:
    ticket = state(status, assigned=assigned)
    for target in available_transitions(ticket, actor):
        apply_transition(ticket, target, actor, now=NOW)  # must not raise
