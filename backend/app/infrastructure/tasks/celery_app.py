"""Celery with Redis as broker. Results go to the database, so there is no result
backend. The worker entry point is app/worker.py."""

import uuid

from celery import Celery

from app.infrastructure.tasks import QueueUnavailableError

ANALYZE_TICKET_TASK = "ai.analyze_ticket"
INDEX_DOCUMENT_TASK = "knowledge.index_document"
# Periodic jobs, started by `celery beat` (see create_worker_app).
SLA_CHECK_TASK = "sla.check"
NOTIFICATIONS_CLEANUP_TASK = "notifications.cleanup"
QUEUE_NAME = "resolveiq"

# Seconds; publishing to a broker that is down must fail fast.
BROKER_CONNECT_TIMEOUT = 3


def create_celery(broker_url: str) -> Celery:
    app = Celery("resolveiq", broker=broker_url, set_as_current=False)
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        task_default_queue=QUEUE_NAME,
        # A job is acknowledged after it ran, so a crashed worker's job is delivered
        # again (jobs are idempotent). One job at a time per worker process.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_timeout=BROKER_CONNECT_TIMEOUT,
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "socket_connect_timeout": BROKER_CONNECT_TIMEOUT,
            "socket_timeout": 5,
            # Unacknowledged jobs are redelivered after this; longer than any job.
            "visibility_timeout": 3600,
        },
        worker_hijack_root_logger=False,
        enable_utc=True,
    )
    return app


class CeleryTaskQueue:
    """Publishes one task by name with a job id; the worker defines the task."""

    def __init__(self, app: Celery, task: str) -> None:
        self._app = app
        self._task = task

    def enqueue(self, job_id: uuid.UUID, *, request_id: str | None = None) -> None:
        try:
            self._app.send_task(
                self._task,
                args=[str(job_id)],
                kwargs={"request_id": request_id},
                retry=False,
            )
        except Exception as error:
            # Only the type: broker errors can contain the connection URL.
            raise QueueUnavailableError(type(error).__name__) from None

    def close(self) -> None:
        self._app.close()


class CeleryAnalysisQueue(CeleryTaskQueue):
    def __init__(self, app: Celery) -> None:
        super().__init__(app, ANALYZE_TICKET_TASK)


class CeleryIndexQueue(CeleryTaskQueue):
    def __init__(self, app: Celery) -> None:
        super().__init__(app, INDEX_DOCUMENT_TASK)
