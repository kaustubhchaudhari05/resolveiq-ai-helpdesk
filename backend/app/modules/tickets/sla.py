"""SLA deadlines (pure).

Each priority has a first-response and a resolution target in calendar hours,
counted from the ticket's creation. The resolution clock stops while the ticket
is WAITING_FOR_EMPLOYEE: on leaving that state the resolution deadline moves by
the time spent waiting. A priority change recalculates both deadlines from the
creation time and keeps the waiting time already added.

First response: the first public staff comment, or a staff move to
WAITING_FOR_EMPLOYEE or RESOLVED. Resolution: the ticket reaches RESOLVED or
CLOSED; reopening it continues the same clock.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from app.modules.tickets.enums import TicketPriority, TicketStatus


@dataclass(frozen=True)
class SlaTarget:
    first_response: timedelta
    resolution: timedelta


TARGETS: dict[TicketPriority, SlaTarget] = {
    TicketPriority.CRITICAL: SlaTarget(timedelta(hours=1), timedelta(hours=4)),
    TicketPriority.HIGH: SlaTarget(timedelta(hours=4), timedelta(hours=24)),
    TicketPriority.MEDIUM: SlaTarget(timedelta(hours=8), timedelta(hours=72)),
    TicketPriority.LOW: SlaTarget(timedelta(hours=24), timedelta(hours=120)),
}

# "Due soon" in the ticket list: a deadline within this time.
DUE_SOON = timedelta(hours=2)

# Statuses in which the resolution target is met (the clocks stop).
DONE_STATUSES = (TicketStatus.RESOLVED, TicketStatus.CLOSED)

# A staff move to one of these counts as the first response.
RESPONSE_STATUSES = frozenset({TicketStatus.WAITING_FOR_EMPLOYEE, TicketStatus.RESOLVED})


@dataclass(frozen=True)
class SlaState:
    first_response_due_at: datetime
    resolution_due_at: datetime
    first_responded_at: datetime | None = None
    paused_at: datetime | None = None
    response_breached_at: datetime | None = None
    resolution_breached_at: datetime | None = None


def initial(created_at: datetime, priority: TicketPriority) -> SlaState:
    target = TARGETS[priority]
    return SlaState(
        first_response_due_at=created_at + target.first_response,
        resolution_due_at=created_at + target.resolution,
    )


def change_priority(
    state: SlaState,
    *,
    created_at: datetime,
    before: TicketPriority,
    after: TicketPriority,
    now: datetime,
) -> SlaState:
    """New deadlines for the new priority, keeping the waiting time added so far.

    A breach mark is cleared when its new deadline is still ahead (and the
    target not met yet): it reflects the current deadline, and the check marks
    it again if that one passes too."""
    if before is after:
        return state
    waited = state.resolution_due_at - (created_at + TARGETS[before].resolution)
    target = TARGETS[after]
    response_due = created_at + target.first_response
    resolution_due = created_at + target.resolution + waited
    response_breached_at = state.response_breached_at
    if response_breached_at is not None and state.first_responded_at is None:
        if response_due > now:
            response_breached_at = None
    resolution_breached_at = state.resolution_breached_at
    if resolution_breached_at is not None and _resolution_ahead(state, resolution_due, now):
        resolution_breached_at = None
    return replace(
        state,
        first_response_due_at=response_due,
        resolution_due_at=resolution_due,
        response_breached_at=response_breached_at,
        resolution_breached_at=resolution_breached_at,
    )


def _resolution_ahead(state: SlaState, resolution_due: datetime, now: datetime) -> bool:
    # While waiting, the deadline still moves by the time waited since the pause.
    if state.paused_at is not None:
        resolution_due += now - state.paused_at
    return resolution_due > now


def change_status(
    state: SlaState,
    *,
    before: TicketStatus,
    after: TicketStatus,
    by_staff: bool,
    now: datetime,
) -> SlaState:
    """Pause on entering WAITING_FOR_EMPLOYEE, resume (moving the resolution
    deadline) on leaving it, and record a staff response."""
    if before is after:
        return state
    if before is TicketStatus.WAITING_FOR_EMPLOYEE and state.paused_at is not None:
        state = replace(
            state,
            resolution_due_at=state.resolution_due_at + max(now - state.paused_at, timedelta(0)),
            paused_at=None,
        )
    if after is TicketStatus.WAITING_FOR_EMPLOYEE:
        state = replace(state, paused_at=now)
    if by_staff and after in RESPONSE_STATUSES:
        state = responded(state, now=now)
    return state


def responded(state: SlaState, *, now: datetime) -> SlaState:
    """Record the first response (later ones change nothing)."""
    if state.first_responded_at is not None:
        return state
    return replace(state, first_responded_at=now)
