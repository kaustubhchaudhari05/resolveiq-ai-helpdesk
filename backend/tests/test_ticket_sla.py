"""SLA deadline rules (pure)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.tickets import sla
from app.modules.tickets.enums import TicketPriority, TicketStatus

CREATED = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)


@pytest.mark.parametrize(
    ("priority", "response_hours", "resolution_hours"),
    [
        (TicketPriority.CRITICAL, 1, 4),
        (TicketPriority.HIGH, 4, 24),
        (TicketPriority.MEDIUM, 8, 72),
        (TicketPriority.LOW, 24, 120),
    ],
)
def test_initial_deadlines_by_priority(
    priority: TicketPriority, response_hours: int, resolution_hours: int
) -> None:
    state = sla.initial(CREATED, priority)

    assert state.first_response_due_at == CREATED + response_hours * HOUR
    assert state.resolution_due_at == CREATED + resolution_hours * HOUR
    assert state.first_responded_at is None
    assert state.paused_at is None


def test_every_priority_has_a_target() -> None:
    assert set(sla.TARGETS) == set(TicketPriority)
    for target in sla.TARGETS.values():
        assert target.first_response < target.resolution


# --- waiting for the employee ----------------------------------------------------------


def test_waiting_pauses_and_resuming_moves_the_resolution_deadline() -> None:
    state = sla.initial(CREATED, TicketPriority.HIGH)

    paused = sla.change_status(
        state,
        before=TicketStatus.IN_PROGRESS,
        after=TicketStatus.WAITING_FOR_EMPLOYEE,
        by_staff=True,
        now=CREATED + 2 * HOUR,
    )
    assert paused.paused_at == CREATED + 2 * HOUR
    assert paused.resolution_due_at == state.resolution_due_at

    resumed = sla.change_status(
        paused,
        before=TicketStatus.WAITING_FOR_EMPLOYEE,
        after=TicketStatus.IN_PROGRESS,
        by_staff=False,
        now=CREATED + 5 * HOUR,
    )
    assert resumed.paused_at is None
    assert resumed.resolution_due_at == state.resolution_due_at + 3 * HOUR
    # The first-response deadline does not move.
    assert resumed.first_response_due_at == state.first_response_due_at


def test_two_waiting_periods_add_up() -> None:
    state = sla.initial(CREATED, TicketPriority.MEDIUM)
    for start in (1, 10):
        state = sla.change_status(
            state,
            before=TicketStatus.IN_PROGRESS,
            after=TicketStatus.WAITING_FOR_EMPLOYEE,
            by_staff=True,
            now=CREATED + start * HOUR,
        )
        state = sla.change_status(
            state,
            before=TicketStatus.WAITING_FOR_EMPLOYEE,
            after=TicketStatus.IN_PROGRESS,
            by_staff=False,
            now=CREATED + (start + 2) * HOUR,
        )

    assert state.resolution_due_at == CREATED + 72 * HOUR + 4 * HOUR


def test_resolving_while_waiting_also_resumes() -> None:
    state = sla.change_status(
        sla.initial(CREATED, TicketPriority.HIGH),
        before=TicketStatus.IN_PROGRESS,
        after=TicketStatus.WAITING_FOR_EMPLOYEE,
        by_staff=True,
        now=CREATED + HOUR,
    )

    resolved = sla.change_status(
        state,
        before=TicketStatus.WAITING_FOR_EMPLOYEE,
        after=TicketStatus.RESOLVED,
        by_staff=True,
        now=CREATED + 3 * HOUR,
    )

    assert resolved.paused_at is None
    assert resolved.resolution_due_at == CREATED + 24 * HOUR + 2 * HOUR


def test_same_status_changes_nothing() -> None:
    state = sla.initial(CREATED, TicketPriority.LOW)
    assert (
        sla.change_status(
            state,
            before=TicketStatus.OPEN,
            after=TicketStatus.OPEN,
            by_staff=True,
            now=CREATED + HOUR,
        )
        is state
    )


# --- first response --------------------------------------------------------------------


@pytest.mark.parametrize("target", [TicketStatus.WAITING_FOR_EMPLOYEE, TicketStatus.RESOLVED])
def test_staff_move_to_waiting_or_resolved_is_a_response(target: TicketStatus) -> None:
    state = sla.change_status(
        sla.initial(CREATED, TicketPriority.HIGH),
        before=TicketStatus.IN_PROGRESS,
        after=target,
        by_staff=True,
        now=CREATED + HOUR,
    )
    assert state.first_responded_at == CREATED + HOUR


@pytest.mark.parametrize("target", [TicketStatus.IN_PROGRESS, TicketStatus.CLOSED])
def test_other_staff_moves_are_not_a_response(target: TicketStatus) -> None:
    state = sla.change_status(
        sla.initial(CREATED, TicketPriority.HIGH),
        before=TicketStatus.OPEN,
        after=target,
        by_staff=True,
        now=CREATED + HOUR,
    )
    assert state.first_responded_at is None


def test_requester_moves_are_not_a_response() -> None:
    state = sla.change_status(
        sla.initial(CREATED, TicketPriority.HIGH),
        before=TicketStatus.RESOLVED,
        after=TicketStatus.IN_PROGRESS,
        by_staff=False,
        now=CREATED + HOUR,
    )
    assert state.first_responded_at is None


def test_only_the_first_response_counts() -> None:
    first = sla.responded(sla.initial(CREATED, TicketPriority.LOW), now=CREATED + HOUR)
    assert sla.responded(first, now=CREATED + 5 * HOUR).first_responded_at == CREATED + HOUR


# --- priority changes ------------------------------------------------------------------


def test_priority_change_recalculates_from_creation() -> None:
    state = sla.initial(CREATED, TicketPriority.MEDIUM)

    changed = sla.change_priority(
        state,
        created_at=CREATED,
        before=TicketPriority.MEDIUM,
        after=TicketPriority.CRITICAL,
        now=CREATED + 30 * timedelta(minutes=1),
    )

    assert changed.first_response_due_at == CREATED + HOUR
    assert changed.resolution_due_at == CREATED + 4 * HOUR


def test_priority_change_keeps_the_waiting_time() -> None:
    state = sla.initial(CREATED, TicketPriority.MEDIUM)
    state = sla.change_status(
        state,
        before=TicketStatus.IN_PROGRESS,
        after=TicketStatus.WAITING_FOR_EMPLOYEE,
        by_staff=True,
        now=CREATED + HOUR,
    )
    state = sla.change_status(
        state,
        before=TicketStatus.WAITING_FOR_EMPLOYEE,
        after=TicketStatus.IN_PROGRESS,
        by_staff=False,
        now=CREATED + 6 * HOUR,
    )

    changed = sla.change_priority(
        state,
        created_at=CREATED,
        before=TicketPriority.MEDIUM,
        after=TicketPriority.HIGH,
        now=CREATED + 7 * HOUR,
    )

    assert changed.resolution_due_at == CREATED + 24 * HOUR + 5 * HOUR


def test_same_priority_changes_nothing() -> None:
    state = sla.initial(CREATED, TicketPriority.HIGH)
    assert (
        sla.change_priority(
            state,
            created_at=CREATED,
            before=TicketPriority.HIGH,
            after=TicketPriority.HIGH,
            now=CREATED,
        )
        is state
    )


def test_lower_priority_clears_breaches_whose_new_deadline_is_ahead() -> None:
    now = CREATED + 5 * HOUR
    breached = sla.SlaState(
        first_response_due_at=CREATED + HOUR,
        resolution_due_at=CREATED + 4 * HOUR,
        response_breached_at=CREATED + HOUR,
        resolution_breached_at=CREATED + 4 * HOUR,
    )

    changed = sla.change_priority(
        breached,
        created_at=CREATED,
        before=TicketPriority.CRITICAL,
        after=TicketPriority.MEDIUM,
        now=now,
    )

    assert changed.response_breached_at is None  # due at 8 h
    assert changed.resolution_breached_at is None  # due at 72 h


def test_breaches_whose_new_deadline_passed_stay() -> None:
    now = CREATED + 10 * HOUR
    breached = sla.SlaState(
        first_response_due_at=CREATED + HOUR,
        resolution_due_at=CREATED + 4 * HOUR,
        response_breached_at=CREATED + HOUR,
        resolution_breached_at=CREATED + 4 * HOUR,
    )

    changed = sla.change_priority(
        breached,
        created_at=CREATED,
        before=TicketPriority.CRITICAL,
        after=TicketPriority.MEDIUM,
        now=now,
    )

    assert changed.response_breached_at == CREATED + HOUR  # 8 h passed
    assert changed.resolution_breached_at is None  # 72 h ahead


def test_answered_response_breach_stays() -> None:
    breached = sla.SlaState(
        first_response_due_at=CREATED + HOUR,
        resolution_due_at=CREATED + 4 * HOUR,
        first_responded_at=CREATED + 2 * HOUR,
        response_breached_at=CREATED + HOUR,
    )

    changed = sla.change_priority(
        breached,
        created_at=CREATED,
        before=TicketPriority.CRITICAL,
        after=TicketPriority.LOW,
        now=CREATED + 3 * HOUR,
    )

    assert changed.response_breached_at == CREATED + HOUR
