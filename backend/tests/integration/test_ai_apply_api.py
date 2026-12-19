"""Applying AI suggestions to a ticket: what changes, what is audited, and who may.

Acme: alice ORG_ADMIN, sam SUPPORT_AGENT, emma EMPLOYEE. Globex: oscar ORG_ADMIN.
"""

import asyncio
import threading
import uuid
from typing import Any

import pytest
from alembic import command
from httpx import Response
from sqlalchemy import text

from app.infrastructure.database import Database
from app.infrastructure.llm import LlmError, LlmErrorCode
from tests.integration.ai_helpers import ANSWER, create, fake, last_job, run_job, sql
from tests.integration.api_helpers import Api, error_code
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration

ALL = ["category", "affectedService", "priority"]


def succeed(
    api: Api, url: str, answer: Any = ANSWER, user: str = "emma", org: str | None = None
) -> tuple[int, uuid.UUID]:
    """A ticket whose analysis succeeded: (number, analysis id)."""
    number = create(api, user, org)
    analysis_id = last_job(api)
    run_job(url, fake(answer), analysis_id)
    return number, analysis_id


def apply(
    api: Api,
    number: int,
    analysis_id: uuid.UUID | str,
    fields: Any = ALL,
    user: str = "sam",
    org: str | None = None,
) -> Response:
    return api.call(
        "POST",
        f"/tickets/{number}/ai-analysis/{analysis_id}/apply",
        user,
        org or api.acme,
        json={"fields": fields},
    )


def history(api: Api, number: int) -> list[dict[str, Any]]:
    response = api.call("GET", f"/tickets/{number}/history", "alice", api.acme)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def ai_events(api: Api, number: int) -> list[dict[str, Any]]:
    return [e for e in history(api, number) if e["action"] == "ticket.ai_suggestion_applied"]


# --- applying ----------------------------------------------------------------------


def test_staff_apply_all_suggestions(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    response = apply(api, number, analysis_id)

    assert response.status_code == 200, response.text
    ticket = response.json()
    assert (ticket["category"], ticket["affectedService"], ticket["priority"]) == (
        "EMAIL",
        "Outlook",
        "HIGH",
    )
    assert (ticket["status"], ticket["assignee"]) == ("OPEN", None)
    assert ticket["number"] == number
    [event] = ai_events(api, number)
    assert event["actor"]["username"] == "sam"
    assert event["changes"] == {
        "analysisId": str(analysis_id),
        "category": {"from": None, "to": "EMAIL"},
        "priority": {"from": "MEDIUM", "to": "HIGH"},
        "affectedService": {"changed": True},
    }
    assert "ticket.updated" not in [e["action"] for e in history(api, number)]


def test_audit_log_records_the_ai_change_without_ticket_text(
    api: Api, migrated_database_url: str
) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    apply(api, number, analysis_id)

    response = api.call("GET", "/organization/audit-events", "alice", api.acme)
    [event] = [e for e in response.json()["items"] if e["action"] == "ticket.ai_suggestion_applied"]
    assert event["requestId"] is not None
    assert "Outlook" not in str(event)


def test_apply_a_subset(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    ticket = apply(api, number, analysis_id, ["priority"]).json()

    assert (ticket["category"], ticket["affectedService"], ticket["priority"]) == (
        None,
        None,
        "HIGH",
    )
    [event] = ai_events(api, number)
    assert set(event["changes"]) == {"analysisId", "priority"}


def test_only_differing_fields_are_recorded(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)
    api.call("PATCH", f"/tickets/{number}", "sam", api.acme, json={"priority": "HIGH"})

    apply(api, number, analysis_id)

    [event] = ai_events(api, number)
    assert "priority" not in event["changes"]
    assert event["changes"]["category"] == {"from": None, "to": "EMAIL"}


def test_nothing_to_change_writes_no_event(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)
    assert apply(api, number, analysis_id).status_code == 200
    before = history(api, number)

    again = apply(api, number, analysis_id)

    assert again.status_code == 200
    assert again.json()["priority"] == "HIGH"
    assert history(api, number) == before


def test_ticket_changed_since_the_analysis_can_still_be_applied(
    api: Api, migrated_database_url: str
) -> None:
    number, analysis_id = succeed(api, migrated_database_url)
    api.call("PATCH", f"/tickets/{number}", "emma", api.acme, json={"description": "More."})

    assert apply(api, number, analysis_id).status_code == 200


def test_apply_waits_for_a_concurrent_edit(api: Api, migrated_database_url: str) -> None:
    """The apply locks the ticket row; an edit holding the lock finishes first and
    the apply then sees its result."""
    number, analysis_id = succeed(api, migrated_database_url)
    results: list[Response] = []

    async def edit_while_applying() -> threading.Thread:
        database = Database(migrated_database_url)
        try:
            async with database.session() as session:
                params = {"org": api.acme, "number": number}
                await session.execute(
                    text(
                        "SELECT id FROM tickets "
                        "WHERE organization_id = :org AND number = :number FOR UPDATE"
                    ),
                    params,
                )
                worker = threading.Thread(
                    target=lambda: results.append(apply(api, number, analysis_id))
                )
                worker.start()
                await asyncio.sleep(1.0)
                assert worker.is_alive()  # waiting for the row lock
                await session.execute(
                    text(
                        "UPDATE tickets SET priority = 'HIGH' "
                        "WHERE organization_id = :org AND number = :number"
                    ),
                    params,
                )
            return worker
        finally:
            await database.close()

    worker = asyncio.run(edit_while_applying())
    worker.join(timeout=30)

    [response] = results
    assert response.status_code == 200, response.text
    assert response.json()["priority"] == "HIGH"
    [event] = ai_events(api, number)
    assert "priority" not in event["changes"]


# --- refused -----------------------------------------------------------------------


def test_unknown_analysis(api: Api, migrated_database_url: str) -> None:
    number, _ = succeed(api, migrated_database_url)

    response = apply(api, number, uuid.uuid4())

    assert response.status_code == 404
    assert error_code(response) == "AI_ANALYSIS_NOT_FOUND"


def test_analysis_of_another_ticket(api: Api, migrated_database_url: str) -> None:
    first, first_analysis = succeed(api, migrated_database_url)
    second, _ = succeed(api, migrated_database_url)

    response = apply(api, second, first_analysis)

    assert response.status_code == 404
    assert error_code(response) == "AI_ANALYSIS_NOT_FOUND"
    assert api.call("GET", f"/tickets/{first}", "sam", api.acme).json()["priority"] == "MEDIUM"


def test_analysis_of_another_organization(api: Api, migrated_database_url: str) -> None:
    globex_number, globex_analysis = succeed(
        api, migrated_database_url, user="oscar", org=api.globex
    )
    acme_number, _ = succeed(api, migrated_database_url)
    assert globex_number == acme_number == 1

    response = apply(api, acme_number, globex_analysis)

    assert response.status_code == 404
    assert error_code(response) == "AI_ANALYSIS_NOT_FOUND"
    globex = api.call("GET", "/tickets/1", "oscar", api.globex).json()
    assert globex["priority"] == "MEDIUM"


def test_unknown_ticket(api: Api) -> None:
    response = apply(api, 99, uuid.uuid4())

    assert response.status_code == 404
    assert error_code(response) == "TICKET_NOT_FOUND"


def test_pending_analysis_is_not_ready(api: Api) -> None:
    number = create(api)

    response = apply(api, number, last_job(api))

    assert response.status_code == 409
    assert error_code(response) == "AI_ANALYSIS_NOT_READY"


def test_failed_analysis_is_not_ready(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url, answer=LlmError(LlmErrorCode.TIMEOUT))

    response = apply(api, number, analysis_id)

    assert response.status_code == 409
    assert error_code(response) == "AI_ANALYSIS_NOT_READY"


def test_outdated_analysis(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)
    newer = api.call("POST", f"/tickets/{number}/ai-analysis", "alice", api.acme)
    assert newer.status_code == 202, newer.text

    response = apply(api, number, analysis_id)

    assert response.status_code == 409
    assert error_code(response) == "AI_ANALYSIS_OUTDATED"


def test_closed_ticket(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)
    api.call("PATCH", f"/tickets/{number}", "emma", api.acme, json={"status": "CLOSED"})

    response = apply(api, number, analysis_id)

    assert response.status_code == 409
    assert error_code(response) == "TICKET_CLOSED"


def test_field_without_suggestion(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(
        api, migrated_database_url, answer={**ANSWER, "affected_service": ""}
    )

    response = apply(api, number, analysis_id, ["priority", "affectedService"])

    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"
    assert response.json()["error"]["details"]["fields"] == [
        {"field": "fields", "message": "No suggestion for affectedService."}
    ]
    assert ai_events(api, number) == []


@pytest.mark.parametrize(
    "body",
    [
        {"fields": []},
        {"fields": ["status"]},
        {"fields": ["assigneeId"]},
        {"fields": ["priority", "priority"]},
        {"fields": [*ALL, "summary"]},
        {"fields": ["priority"], "priority": "LOW"},
        {},
    ],
)
def test_invalid_body(api: Api, migrated_database_url: str, body: dict[str, Any]) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    response = api.call(
        "POST", f"/tickets/{number}/ai-analysis/{analysis_id}/apply", "sam", api.acme, json=body
    )

    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"


def test_invalid_analysis_id(api: Api) -> None:
    response = apply(api, 1, "not-a-uuid")

    assert response.status_code == 422


# --- permissions -------------------------------------------------------------------


def test_employee_cannot_apply_even_on_their_own_ticket(
    api: Api, migrated_database_url: str
) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    response = apply(api, number, analysis_id, user="emma")

    assert response.status_code == 403
    assert ai_events(api, number) == []


def test_admin_can_apply(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    assert apply(api, number, analysis_id, user="alice").status_code == 200


def test_non_member_cannot_apply(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    response = apply(api, number, analysis_id, user="oscar")

    assert response.status_code == 403


# --- migration ---------------------------------------------------------------------


def test_downgrade_keeps_applied_events_as_updates(api: Api, migrated_database_url: str) -> None:
    number, analysis_id = succeed(api, migrated_database_url)
    apply(api, number, analysis_id)
    config = alembic_config(migrated_database_url)

    command.downgrade(config, "0005")
    try:
        rows = sql(
            migrated_database_url,
            "SELECT action, changes->>'analysisId' FROM audit_events WHERE changes ? 'analysisId'",
        )
    finally:
        command.upgrade(config, "head")

    assert rows == [("ticket.updated", str(analysis_id))]


# --- staleness ---------------------------------------------------------------------


def changed_flag(api: Api, number: int) -> bool:
    response = api.call("GET", f"/tickets/{number}/ai-analysis", "sam", api.acme)
    return bool(response.json()["ticketChanged"])


def test_applying_suggestions_does_not_make_the_analysis_stale(
    api: Api, migrated_database_url: str
) -> None:
    number, analysis_id = succeed(api, migrated_database_url)

    apply(api, number, analysis_id)

    assert changed_flag(api, number) is False


def test_status_and_staff_field_changes_do_not_make_it_stale(
    api: Api, migrated_database_url: str
) -> None:
    number, _ = succeed(api, migrated_database_url)

    api.call("PATCH", f"/tickets/{number}", "sam", api.acme, json={"priority": "LOW"})
    api.call("PATCH", f"/tickets/{number}", "emma", api.acme, json={"status": "CLOSED"})

    assert changed_flag(api, number) is False


@pytest.mark.parametrize(
    ("user", "change"),
    [
        ("emma", {"title": "Outlook still asks"}),
        ("emma", {"description": "Also on my phone now."}),
        ("sam", {"affectedService": "Exchange"}),
    ],
)
def test_editing_what_the_model_read_makes_it_stale(
    api: Api, migrated_database_url: str, user: str, change: dict[str, str]
) -> None:
    number, _ = succeed(api, migrated_database_url)

    api.call("PATCH", f"/tickets/{number}", user, api.acme, json=change)

    assert changed_flag(api, number) is True
