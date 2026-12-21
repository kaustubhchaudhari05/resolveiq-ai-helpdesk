"""Queues a committed indexing job; if the queue is down the document becomes
FAILED (AI_QUEUE_UNAVAILABLE) so it does not wait forever."""

import logging
import uuid
from functools import partial

import anyio.to_thread

from app.infrastructure.database import Database
from app.modules.knowledge.indexing import mark_not_queued
from app.modules.knowledge.queue import IndexQueue, QueueUnavailableError

logger = logging.getLogger("app.knowledge")


class IndexDispatcher:
    def __init__(self, database: Database, queue: IndexQueue) -> None:
        self._database = database
        self._queue = queue

    async def dispatch(self, job_id: uuid.UUID, *, request_id: str | None = None) -> bool:
        """Call only after the document's job id is committed. True if queued."""
        try:
            # Publishing blocks (broker I/O), so it runs in a worker thread.
            await anyio.to_thread.run_sync(
                partial(self._queue.enqueue, job_id, request_id=request_id)
            )
            return True
        except QueueUnavailableError as error:
            logger.warning(
                "knowledge index not queued",
                extra={"jobId": str(job_id), "requestId": request_id, "errorType": str(error)},
            )
        try:
            async with self._database.session() as session:
                await mark_not_queued(session, job_id)
        except Exception as error:
            logger.error(
                "knowledge index state not saved",
                extra={"jobId": str(job_id), "errorType": type(error).__name__},
            )
        return False
