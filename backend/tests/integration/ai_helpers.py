"""Shared helpers for the AI integration tests (test database, fake LLM)."""

import asyncio
import uuid
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from sqlalchemy import text

from app.infrastructure.database import Database
from app.infrastructure.llm.fake import FakeLlmClient
from app.modules.ai.analysis import OPERATION
from app.modules.ai.models import AnalysisStatus
from app.modules.ai.service import run_analysis
from tests.integration.api_helpers import Api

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
