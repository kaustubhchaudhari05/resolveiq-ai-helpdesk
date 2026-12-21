"""Background job definitions (the worker's composition root).

`create_worker_app(settings)` builds the Celery app with its tasks; app/worker.py
calls it with the real settings. Each job runs its async code with asyncio.run
and its own database engine, because an engine is bound to one event loop.
"""

import asyncio
import uuid

from celery import Celery
from sqlalchemy.exc import InterfaceError, OperationalError

from app.core.config import Settings
from app.infrastructure.database import Database
from app.infrastructure.llm import (
    EmbeddingClient,
    LlmClient,
    create_embedding_client,
    create_llm_client,
)
from app.infrastructure.llm.fake import FakeLlmClient
from app.infrastructure.tasks.celery_app import (
    ANALYZE_TICKET_TASK,
    INDEX_DOCUMENT_TASK,
    create_celery,
)
from app.modules.ai.analysis import OPERATION, fake_answer
from app.modules.ai.service import run_analysis
from app.modules.knowledge.indexing import run_indexing

# Infrastructure failures before the job changed anything; the LLM call has its
# own retries and its failures are stored on the analysis (or document) instead.
RETRY_ON = (OSError, OperationalError, InterfaceError)
MAX_JOB_RETRIES = 3


def create_llm(settings: Settings) -> LlmClient:
    llm = create_llm_client(settings)
    if isinstance(llm, FakeLlmClient):
        llm.script(OPERATION, fake_answer)
    return llm


async def analyze_ticket(
    settings: Settings, analysis_id: uuid.UUID, request_id: str | None
) -> None:
    database = Database(settings.database_url.get_secret_value())
    llm = create_llm(settings)
    try:
        await run_analysis(database, llm, analysis_id, request_id=request_id)
    finally:
        await llm.aclose()
        await database.close()


async def index_document(settings: Settings, job_id: uuid.UUID, request_id: str | None) -> None:
    database = Database(settings.database_url.get_secret_value())
    embedder: EmbeddingClient = create_embedding_client(settings)
    try:
        await run_indexing(database, embedder, job_id, request_id=request_id)
    finally:
        await embedder.aclose()
        await database.close()


def create_worker_app(settings: Settings) -> Celery:
    app = create_celery(settings.redis_url.get_secret_value())

    def analyze_ticket_job(analysis_id: str, request_id: str | None = None) -> None:
        asyncio.run(analyze_ticket(settings, uuid.UUID(analysis_id), request_id))

    app.task(
        name=ANALYZE_TICKET_TASK,
        autoretry_for=RETRY_ON,
        max_retries=MAX_JOB_RETRIES,
        retry_backoff=True,
        retry_jitter=True,
    )(analyze_ticket_job)

    def index_document_job(job_id: str, request_id: str | None = None) -> None:
        asyncio.run(index_document(settings, uuid.UUID(job_id), request_id))

    app.task(
        name=INDEX_DOCUMENT_TASK,
        autoretry_for=RETRY_ON,
        max_retries=MAX_JOB_RETRIES,
        retry_backoff=True,
        retry_jitter=True,
    )(index_document_job)
    return app
