"""Ticket status rules: which moves exist, who may make them, and their timestamps.

Pure and deterministic: no database, no clock (the caller passes `now`), no role
names. The caller decides whether the actor is staff (permission to work on any
ticket of the organization) or the ticket's requester.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.core.errors import ConflictError, ForbiddenError
from app.modules.tickets.enums import TicketStatus

OPEN = TicketStatus.OPEN
IN_PROGRESS = TicketStatus.IN_PROGRESS
WAITING = TicketStatus.WAITING_FOR_EMPLOYEE
RESOLVED = TicketStatus.RESOLVED
CLOSED = TicketStatus.CLOSED


class Actor(StrEnum):
    STAFF = "STAFF"
    REQUESTER = "REQUESTER"


TRANSITIONS: dict[TicketStatus, frozenset[TicketStatus]] = {
    OPEN: frozenset({IN_PROGRESS, WAITING, RESOLVED, CLOSED}),
    IN_PROGRESS: frozenset({OPEN, WAITING, RESOLVED}),
    WAITING: frozenset({IN_PROGRESS, RESOLVED}),
    RESOLVED: frozenset({CLOSED, IN_PROGRESS}),
    CLOSED: frozenset(),
}

# Staff may make every move above; the requester only these.
REQUESTER_TRANSITIONS: frozenset[tuple[TicketStatus, TicketStatus]] = frozenset(
    {
        (RESOLVED, CLOSED),  # accept the fix
        (RESOLVED, IN_PROGRESS),  # not fixed: reopen
        (OPEN, CLOSED),  # withdraw before work starts
        (WAITING, IN_PROGRESS),  # "I have replied"
    }
)


@dataclass(frozen=True)
class TicketState:
    status: TicketStatus
    has_assignee: bool
    resolved_at: datetime | None = None
    closed_at: datetime | None = None


@dataclass(frozen=True)
class TransitionResult:
    status: TicketStatus
    resolved_at: datetime | None
    closed_at: datetime | None


def is_valid_transition(current: TicketStatus, target: TicketStatus) -> bool:
    return target in TRANSITIONS[current]


def actor_may(actor: Actor, current: TicketStatus, target: TicketStatus) -> bool:
    if not is_valid_transition(current, target):
        return False
    return actor is Actor.STAFF or (current, target) in REQUESTER_TRANSITIONS


def available_transitions(state: TicketState, actor: Actor) -> frozenset[TicketStatus]:
    """The statuses the actor can request now (for showing buttons in the UI)."""
    return frozenset(
        target
        for target in TRANSITIONS[state.status]
        if actor_may(actor, state.status, target)
        and (target is not IN_PROGRESS or state.has_assignee or actor is Actor.REQUESTER)
    )


def apply_transition(
    state: TicketState, target: TicketStatus, actor: Actor, *, now: datetime
) -> TransitionResult:
    """Validate a status change and return the new status and timestamps.

    `state.has_assignee` must describe the ticket after any assignment made in the
    same update. A requester sending an unassigned ticket back to work puts it in
    the OPEN queue instead of IN_PROGRESS, because IN_PROGRESS needs an owner.
    """
    if not is_valid_transition(state.status, target):
        raise ConflictError(
            "INVALID_TRANSITION",
            f"A ticket cannot move from {state.status.value} to {target.value}.",
        )
    if not actor_may(actor, state.status, target):
        raise ForbiddenError("You cannot move this ticket to that status.")

    status = target
    if target is IN_PROGRESS and not state.has_assignee:
        if actor is Actor.STAFF:
            raise ConflictError(
                "ASSIGNEE_REQUIRED", "Assign the ticket before moving it to IN_PROGRESS."
            )
        status = OPEN

    resolved_at = state.resolved_at
    closed_at = state.closed_at
    if status is RESOLVED:
        resolved_at = now
    elif state.status is RESOLVED and status is not CLOSED:
        resolved_at = None  # reopened
    if status is CLOSED:
        closed_at = now
    return TransitionResult(status=status, resolved_at=resolved_at, closed_at=closed_at)
