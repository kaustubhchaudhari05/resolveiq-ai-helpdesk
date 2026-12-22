"""Background job definitions (the worker's composition root).

`create_worker_app(settings)` builds the Celery app with its tasks; app/worker.py
calls it with the real settings. Each job runs its async code with asyncio.run
and its own database engine, because an engine is bound to one event loop.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from celery import Celery
from celery.schedules import crontab
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.infrastructure.database import Database
from app.infrastructure.events import RedisEventBus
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
    NOTIFICATIONS_CLEANUP_TASK,
    SLA_CHECK_TASK,
    create_celery,
)
from app.modules.ai.analysis import OPERATION, fake_answer
from app.modules.ai.service import run_analysis
from app.modules.knowledge.indexing import run_indexing
from app.modules.notifications import service as notifications
from app.modules.realtime import domain
from app.modules.realtime.bus import EventBus
from app.modules.realtime.events import Event
from app.modules.tickets.breaches import check_breaches

logger = logging.getLogger(__name__)

# Infrastructure failures before the job changed anything; the LLM call has its
# own retries and its failures are stored on the analysis (or document) instead.
RETRY_ON = (OSError, OperationalError, InterfaceError)
MAX_JOB_RETRIES = 3

SLA_CHECK_SECONDS = 60.0
# A check that waited longer than this (worker down or busy) is dropped: the
# next one does the same work.
SLA_CHECK_EXPIRES_SECONDS = 55


def create_llm(settings: Settings) -> LlmClient:
    llm = create_llm_client(settings)
    if isinstance(llm, FakeLlmClient):
        llm.script(OPERATION, fake_answer)
    return llm


EventBusFactory = Callable[[], EventBus]


def redis_event_bus(settings: Settings) -> EventBusFactory:
    return lambda: RedisEventBus(settings.redis_url.get_secret_value())


async def publish_state(
    new_bus: EventBusFactory,
    database: Database,
    build: Callable[[AsyncSession], Awaitable[Event | None]],
) -> None:
    """Tell open pages about the job's outcome (best effort: a failure here
    never fails or retries the job; pages also reload when they reconnect)."""
    try:
        async with database.session() as session:
            event = await build(session)
    except Exception as error:
        logger.warning("realtime event not built", extra={"errorType": type(error).__name__})
        return
    if event is None:
        return
    bus = new_bus()
    try:
        await bus.publish(event)
    finally:
        await bus.close()


async def analyze_ticket(
    settings: Settings,
    analysis_id: uuid.UUID,
    request_id: str | None,
    new_bus: EventBusFactory | None = None,
) -> None:
    database = Database(settings.database_url.get_secret_value())
    llm = create_llm(settings)
    try:
        await run_analysis(database, llm, analysis_id, request_id=request_id)
        await publish_state(
            new_bus or redis_event_bus(settings),
            database,
            lambda session: domain.analysis_event(session, analysis_id),
        )
    finally:
        await llm.aclose()
        await database.close()


async def index_document(
    settings: Settings,
    job_id: uuid.UUID,
    request_id: str | None,
    new_bus: EventBusFactory | None = None,
) -> None:
    database = Database(settings.database_url.get_secret_value())
    embedder: EmbeddingClient = create_embedding_client(settings)
    try:
        await run_indexing(database, embedder, job_id, request_id=request_id)
        await publish_state(
            new_bus or redis_event_bus(settings),
            database,
            lambda session: domain.indexing_event(session, job_id),
        )
    finally:
        await embedder.aclose()
        await database.close()


async def check_sla(
    settings: Settings,
    new_bus: EventBusFactory | None = None,
    *,
    now: datetime | None = None,
) -> int:
    """Mark missed deadlines, then announce them (after the commit). Returns the
    number of breaches marked."""
    database = Database(settings.database_url.get_secret_value())
    try:
        async with database.session() as session:
            breaches = await check_breaches(session, now=now or datetime.now(UTC))
        if breaches:
            logger.info(
                "sla breaches marked",
                extra={
                    "count": len(breaches),
                    "notifications": sum(len(b.notifications) for b in breaches),
                },
            )
            events: list[Event] = []
            for breach in breaches:
                events.append(domain.ticket_changed(breach.ticket))
                events.extend(domain.notifications_created(breach.notifications))
            bus = (new_bus or redis_event_bus(settings))()
            try:
                for event in events:
                    await bus.publish(event)
            finally:
                await bus.close()
        return len(breaches)
    finally:
        await database.close()


async def cleanup_notifications(settings: Settings, *, now: datetime | None = None) -> int:
    database = Database(settings.database_url.get_secret_value())
    try:
        async with database.session() as session:
            deleted = await notifications.delete_expired(session, now=now or datetime.now(UTC))
        logger.info("notifications cleaned up", extra={"count": deleted})
        return deleted
    finally:
        await database.close()


def create_worker_app(settings: Settings, *, new_bus: EventBusFactory | None = None) -> Celery:
    """`new_bus` makes the per-job event bus (default: Redis from the settings)."""
    app = create_celery(settings.redis_url.get_secret_value())

    def analyze_ticket_job(analysis_id: str, request_id: str | None = None) -> None:
        asyncio.run(analyze_ticket(settings, uuid.UUID(analysis_id), request_id, new_bus))

    app.task(
        name=ANALYZE_TICKET_TASK,
        # Not in Celery's process-wide registry: each worker app keeps its own job.
        shared=False,
        autoretry_for=RETRY_ON,
        max_retries=MAX_JOB_RETRIES,
        retry_backoff=True,
        retry_jitter=True,
    )(analyze_ticket_job)

    def index_document_job(job_id: str, request_id: str | None = None) -> None:
        asyncio.run(index_document(settings, uuid.UUID(job_id), request_id, new_bus))

    app.task(
        name=INDEX_DOCUMENT_TASK,
        shared=False,
        autoretry_for=RETRY_ON,
        max_retries=MAX_JOB_RETRIES,
        retry_backoff=True,
        retry_jitter=True,
    )(index_document_job)

    def check_sla_job() -> None:
        asyncio.run(check_sla(settings, new_bus))

    app.task(name=SLA_CHECK_TASK, shared=False)(check_sla_job)

    def cleanup_notifications_job() -> None:
        asyncio.run(cleanup_notifications(settings))

    app.task(name=NOTIFICATIONS_CLEANUP_TASK, shared=False)(cleanup_notifications_job)

    # Run by a separate `celery -A app.worker:celery_app beat` process.
    app.conf.beat_schedule = {
        SLA_CHECK_TASK: {
            "task": SLA_CHECK_TASK,
            "schedule": SLA_CHECK_SECONDS,
            "options": {"expires": SLA_CHECK_EXPIRES_SECONDS},
        },
        NOTIFICATIONS_CLEANUP_TASK: {
            "task": NOTIFICATIONS_CLEANUP_TASK,
            "schedule": crontab(hour=3, minute=15),
        },
    }
    return app
