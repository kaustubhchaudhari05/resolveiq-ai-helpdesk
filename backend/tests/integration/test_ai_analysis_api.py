"""AI analyses against the test database: queuing, the worker job, the API,
permissions and tenant isolation. The LLM is always the fake client.

Acme: alice ORG_ADMIN, sam SUPPORT_AGENT, emma EMPLOYEE. Globex: oscar ORG_ADMIN.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

import pytest
import redis
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.database import Database
from app.infrastructure.llm import LlmError, LlmErrorCode
from app.infrastructure.llm.fake import FakeLlmClient
from app.infrastructure.tasks.celery_app import (
    ANALYZE_TICKET_TASK,
    QUEUE_NAME,
    CeleryAnalysisQueue,
    create_celery,
)
from app.jobs import create_worker_app
from app.modules.ai.analysis import INSTRUCTIONS, OPERATION
from app.modules.ai.models import AnalysisStatus
from app.modules.ai.service import run_analysis
from tests.conftest import make_settings
from tests.integration.api_helpers import Api, error_code

pytestmark = pytest.mark.integration

T = TypeVar("T")

NEW_TICKET = {
    "title": "Outlook asks for my password",
    "description": "Since this morning Outlook on my laptop keeps prompting. Webmail works.",
}
ANSWER = {
    "category": "EMAIL",
    "affected_service": "Outlook",
    "priority": "HIGH",
    "priority_reason": "One person cannot use mail on the laptop.",
    "summary": "Outlook on a laptop keeps asking for a password; webmail works.",
}


def run(url: str, work: Callable[[Database], Coroutine[Any, Any, T]]) -> T:
    async def go() -> T:
        database = Database(url)
        try:
            return await work(database)
        finally:
            await database.close()

    return asyncio.run(go())


def run_job(url: str, llm: FakeLlmClient, analysis_id: uuid.UUID) -> AnalysisStatus | None:
    return run(url, lambda db: run_analysis(db, llm, analysis_id, request_id="job-req"))


def sql(url: str, statement: str, **params: Any) -> list[Any]:
    async def work(database: Database) -> list[Any]:
        async with database.session() as session:
            result = await session.execute(text(statement), params)
            return list(result.all()) if statement.lstrip().startswith("SELECT") else []

    return run(url, work)


def fake(answer: Any = ANSWER) -> FakeLlmClient:
    return FakeLlmClient({OPERATION: answer})


def create(api: Api, user: str = "emma", org: str | None = None, **fields: Any) -> int:
    response = api.call("POST", "/tickets", user, org or api.acme, json={**NEW_TICKET, **fields})
    assert response.status_code == 201, response.text
    return int(response.json()["number"])


def last_job(api: Api) -> uuid.UUID:
    return api.queue.jobs[-1][0]


def analysis(api: Api, number: int, user: str = "alice", org: str | None = None) -> Any:
    response = api.call("GET", f"/tickets/{number}/ai-analysis", user, org or api.acme)
    assert response.status_code == 200, response.text
    return response.json()


# --- queued with a new ticket ------------------------------------------------------


def test_new_ticket_queues_an_analysis(api: Api) -> None:
    number = create(api)

    assert len(api.queue.jobs) == 1
    analysis_id, request_id = api.queue.jobs[0]
    body = analysis(api, number)
    assert body["id"] == str(analysis_id)
    assert request_id is not None
    assert body["status"] == "PENDING"
    assert body["requestedBy"] is None
    assert body["summary"] is None
    assert body["provider"] is None
    assert body["ticketChanged"] is False


def test_ticket_is_created_when_the_queue_is_down(api: Api) -> None:
    api.queue.fail = True

    number = create(api)

    body = analysis(api, number)
    assert body["status"] == "FAILED"
    assert body["errorCode"] == "AI_QUEUE_UNAVAILABLE"
    assert body["completedAt"] is not None
    assert api.call("GET", f"/tickets/{number}", "emma", api.acme).status_code == 200


# --- the worker job ----------------------------------------------------------------


def test_job_stores_the_suggestion_without_changing_the_ticket(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api)
    llm = fake()

    status = run_job(migrated_database_url, llm, last_job(api))

    assert status is AnalysisStatus.SUCCEEDED
    body = analysis(api, number)
    assert body["status"] == "SUCCEEDED"
    assert {k: body[k] for k in ("category", "priority", "summary")} == {
        "category": "EMAIL",
        "priority": "HIGH",
        "summary": ANSWER["summary"],
    }
    assert body["affectedService"] == "Outlook"
    assert body["priorityReason"] == ANSWER["priority_reason"]
    assert body["provider"] == "fake"
    assert body["model"] == "fake-scripted"
    assert body["durationMs"] is not None
    assert body["startedAt"] is not None and body["completedAt"] is not None
    assert body["errorCode"] is None
    assert body["ticketChanged"] is False
    ticket = api.call("GET", f"/tickets/{number}", "alice", api.acme).json()
    assert (ticket["category"], ticket["priority"], ticket["affectedService"]) == (
        None,
        "MEDIUM",
        None,
    )


def test_model_sees_only_the_ticket_text(api: Api, migrated_database_url: str) -> None:
    number = create(api, affectedService="Outlook")
    api.call("POST", f"/tickets/{number}/comments", "sam", api.acme, json={"body": "secret note"})
    llm = fake()

    run_job(migrated_database_url, llm, last_job(api))

    [request] = llm.requests
    assert request.instructions == INSTRUCTIONS
    assert NEW_TICKET["title"] in request.content
    assert NEW_TICKET["description"] in request.content
    assert "Affected service (as reported): Outlook" in request.content
    for private in ("emma", "example.test", "secret note", "sam"):
        assert private not in request.content
    assert request.request_id == "job-req"


def test_empty_affected_service_is_stored_as_none(api: Api, migrated_database_url: str) -> None:
    number = create(api)

    run_job(migrated_database_url, fake({**ANSWER, "affected_service": ""}), last_job(api))

    assert analysis(api, number)["affectedService"] is None


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (LlmError(LlmErrorCode.TIMEOUT), "LLM_TIMEOUT"),
        (LlmError(LlmErrorCode.UNAVAILABLE, "ollama said: secret"), "LLM_UNAVAILABLE"),
        ({**ANSWER, "category": "PRINTERS"}, "LLM_INVALID_OUTPUT"),
    ],
)
def test_llm_failures_are_stored_as_codes(
    api: Api, migrated_database_url: str, answer: Any, code: str
) -> None:
    number = create(api)

    status = run_job(migrated_database_url, fake(answer), last_job(api))

    assert status is AnalysisStatus.FAILED
    body = analysis(api, number)
    assert (body["status"], body["errorCode"]) == ("FAILED", code)
    assert body["summary"] is None
    assert "secret" not in str(body)


def test_unexpected_error_is_an_internal_error(api: Api, migrated_database_url: str) -> None:
    number = create(api)

    def crash(_: Any) -> Any:
        raise RuntimeError("bug with ticket text inside")

    run_job(migrated_database_url, fake(crash), last_job(api))

    body = analysis(api, number)
    assert (body["status"], body["errorCode"]) == ("FAILED", "INTERNAL_ERROR")


def test_job_runs_once(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    llm = fake()
    analysis_id = last_job(api)

    run_job(migrated_database_url, llm, analysis_id)
    first = analysis(api, number)
    second_status = run_job(migrated_database_url, llm, analysis_id)

    assert second_status is None
    assert len(llm.requests) == 1
    assert analysis(api, number) == first


def test_job_for_unknown_analysis_does_nothing(migrated_database_url: str) -> None:
    llm = fake()

    assert run_job(migrated_database_url, llm, uuid.uuid4()) is None
    assert llm.requests == []


def test_closed_ticket_is_not_analysed(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    closed = api.call("PATCH", f"/tickets/{number}", "emma", api.acme, json={"status": "CLOSED"})
    assert closed.status_code == 200, closed.text
    llm = fake()

    status = run_job(migrated_database_url, llm, last_job(api))

    assert status is AnalysisStatus.FAILED
    assert analysis(api, number)["errorCode"] == "TICKET_CLOSED"
    assert llm.requests == []


def test_ticket_changed_after_the_analysis(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    run_job(migrated_database_url, fake(), last_job(api))

    api.call("PATCH", f"/tickets/{number}", "emma", api.acme, json={"description": "More info."})

    assert analysis(api, number)["ticketChanged"] is True


def test_job_logs_metadata_but_never_ticket_text(
    api: Api, migrated_database_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app")
    create(api)

    run_job(migrated_database_url, fake(), last_job(api))

    finished = [r for r in caplog.records if r.getMessage() == "ai analysis finished"]
    assert [getattr(r, "outcome", None) for r in finished] == ["succeeded"]
    for record in caplog.records:
        text_of_record = f"{record.getMessage()} {record.__dict__}"
        assert "Outlook" not in text_of_record
        assert "password" not in text_of_record


def test_celery_task_runs_the_job_with_the_fake_answer(
    api: Api, migrated_database_url: str
) -> None:
    number = create(api)
    worker = create_worker_app(make_settings(database_url=migrated_database_url))

    worker.tasks[ANALYZE_TICKET_TASK].apply(args=[str(last_job(api))]).get()

    body = analysis(api, number)
    assert body["status"] == "SUCCEEDED"
    assert body["summary"] == f"[fake] {NEW_TICKET['title']}"
    assert body["model"] == "fake-scripted"


# --- requesting a new analysis -----------------------------------------------------


def test_staff_request_a_new_analysis(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    run_job(migrated_database_url, fake(), last_job(api))

    response = api.call("POST", f"/tickets/{number}/ai-analysis", "sam", api.acme)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "PENDING"
    assert body["requestedBy"]["username"] == "sam"
    assert api.queue.jobs[-1][0] == uuid.UUID(body["id"])
    assert analysis(api, number)["id"] == body["id"]


def test_one_analysis_at_a_time(api: Api) -> None:
    number = create(api)  # its analysis is still PENDING

    response = api.call("POST", f"/tickets/{number}/ai-analysis", "alice", api.acme)

    assert response.status_code == 409
    assert error_code(response) == "AI_ANALYSIS_IN_PROGRESS"
    assert len(api.queue.jobs) == 1


def test_stale_analysis_is_replaced(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    old_id = last_job(api)
    sql(
        migrated_database_url,
        "UPDATE ticket_ai_analyses SET created_at = now() - interval '20 minutes' WHERE id = :id",
        id=old_id,
    )

    response = api.call("POST", f"/tickets/{number}/ai-analysis", "alice", api.acme)

    assert response.status_code == 202, response.text
    [(status, code)] = sql(
        migrated_database_url,
        "SELECT status, error_code FROM ticket_ai_analyses WHERE id = :id",
        id=old_id,
    )
    assert (status, code) == ("FAILED", "AI_ANALYSIS_ABANDONED")
    # The old job, if it ever runs, does nothing.
    assert run_job(migrated_database_url, fake(), old_id) is None


def test_request_when_the_queue_is_down(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    run_job(migrated_database_url, fake(), last_job(api))
    api.queue.fail = True

    response = api.call("POST", f"/tickets/{number}/ai-analysis", "alice", api.acme)

    assert response.status_code == 503
    assert error_code(response) == "AI_QUEUE_UNAVAILABLE"
    assert analysis(api, number)["errorCode"] == "AI_QUEUE_UNAVAILABLE"
    api.queue.fail = False
    retry = api.call("POST", f"/tickets/{number}/ai-analysis", "alice", api.acme)
    assert retry.status_code == 202, retry.text


def test_closed_ticket_cannot_be_analysed(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    run_job(migrated_database_url, fake(), last_job(api))
    api.call("PATCH", f"/tickets/{number}", "emma", api.acme, json={"status": "CLOSED"})

    response = api.call("POST", f"/tickets/{number}/ai-analysis", "alice", api.acme)

    assert response.status_code == 409
    assert error_code(response) == "TICKET_CLOSED"


def test_unknown_ticket(api: Api) -> None:
    for method in ("GET", "POST"):
        response = api.call(method, "/tickets/99/ai-analysis", "alice", api.acme)
        assert response.status_code == 404
        assert error_code(response) == "TICKET_NOT_FOUND"


def test_ticket_without_analysis(api: Api, migrated_database_url: str) -> None:
    number = create(api)
    sql(migrated_database_url, "DELETE FROM ticket_ai_analyses")

    response = api.call("GET", f"/tickets/{number}/ai-analysis", "alice", api.acme)

    assert response.status_code == 404
    assert error_code(response) == "AI_ANALYSIS_NOT_FOUND"


# --- permissions and tenants -------------------------------------------------------


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_employees_cannot_use_analyses_even_on_their_own_ticket(api: Api, method: str) -> None:
    number = create(api, "emma")

    response = api.call(method, f"/tickets/{number}/ai-analysis", "emma", api.acme)

    assert response.status_code == 403


def test_support_agent_reads_analyses(api: Api) -> None:
    number = create(api)

    assert analysis(api, number, "sam")["status"] == "PENDING"


def test_analyses_stay_in_their_organization(api: Api, migrated_database_url: str) -> None:
    acme_number = create(api, "emma")
    acme_id = last_job(api)
    globex_number = create(api, "oscar", api.globex)
    run_job(migrated_database_url, fake(), acme_id)

    # Same ticket number in both organizations: each sees only its own analysis.
    assert acme_number == globex_number == 1
    globex = analysis(api, 1, "oscar", api.globex)
    assert globex["id"] != str(acme_id)
    assert globex["status"] == "PENDING"
    # Not a member of Acme.
    for method in ("GET", "POST"):
        response = api.call(method, "/tickets/1/ai-analysis", "oscar", api.acme)
        assert response.status_code == 403
    # Alice cannot reach Globex either.
    assert api.call("GET", "/tickets/1/ai-analysis", "alice", api.globex).status_code == 403


# --- database rules ----------------------------------------------------------------


def test_database_allows_one_active_analysis_per_ticket(
    api: Api, migrated_database_url: str
) -> None:
    create(api)
    [(ticket_id, org_id)] = sql(
        migrated_database_url, "SELECT ticket_id, organization_id FROM ticket_ai_analyses"
    )

    with pytest.raises(IntegrityError):
        sql(
            migrated_database_url,
            "INSERT INTO ticket_ai_analyses (organization_id, ticket_id, status) "
            "VALUES (:org, :ticket, 'RUNNING')",
            org=org_id,
            ticket=ticket_id,
        )


def test_database_keeps_analysis_in_the_ticket_organization(
    api: Api, migrated_database_url: str
) -> None:
    create(api)
    [(ticket_id,)] = sql(migrated_database_url, "SELECT ticket_id FROM ticket_ai_analyses")

    with pytest.raises(IntegrityError):
        sql(
            migrated_database_url,
            "INSERT INTO ticket_ai_analyses (organization_id, ticket_id, status) "
            "VALUES (:org, :ticket, 'FAILED')",
            org=api.globex,
            ticket=ticket_id,
        )


@pytest.mark.parametrize(
    "columns",
    [
        "status, error_code) VALUES (:org, :ticket, 'SUCCEEDED', NULL",
        "status, error_code) VALUES (:org, :ticket, 'FAILED', NULL",
        "status, error_code) VALUES (:org, :ticket, 'DONE', 'x'",
    ],
)
def test_database_checks_status_and_results(
    api: Api, migrated_database_url: str, columns: str
) -> None:
    create(api)
    sql(migrated_database_url, "UPDATE ticket_ai_analyses SET status = 'FAILED', error_code = 'x'")
    [(ticket_id,)] = sql(migrated_database_url, "SELECT ticket_id FROM ticket_ai_analyses")

    with pytest.raises(IntegrityError):
        sql(
            migrated_database_url,
            f"INSERT INTO ticket_ai_analyses (organization_id, ticket_id, {columns})",
            org=api.acme,
            ticket=ticket_id,
        )


def test_analyses_are_deleted_with_their_ticket(api: Api, migrated_database_url: str) -> None:
    create(api)

    sql(migrated_database_url, "DELETE FROM tickets")

    assert sql(migrated_database_url, "SELECT id FROM ticket_ai_analyses") == []


# --- the real queue ----------------------------------------------------------------


def test_celery_queue_publishes_to_redis(redis_url: str) -> None:
    queue = CeleryAnalysisQueue(create_celery(redis_url))
    client = redis.Redis.from_url(redis_url)
    client.delete(QUEUE_NAME)
    try:
        queue.enqueue(uuid.uuid4(), request_id="req-1")

        assert client.llen(QUEUE_NAME) == 1
    finally:
        client.delete(QUEUE_NAME)
        client.close()
        queue.close()
