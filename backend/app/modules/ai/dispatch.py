"""Queues a committed analysis; if the queue is down the analysis becomes FAILED
(AI_QUEUE_UNAVAILABLE) so it does not wait forever."""

import logging
import uuid
from functools import partial

import anyio.to_thread

from app.infrastructure.database import Database
from app.modules.ai.queue import AnalysisQueue, QueueUnavailableError
from app.modules.ai.service import mark_not_queued

logger = logging.getLogger("app.ai")


class AnalysisDispatcher:
    def __init__(self, database: Database, queue: AnalysisQueue) -> None:
        self._database = database
        self._queue = queue

    async def dispatch(self, analysis_id: uuid.UUID, *, request_id: str | None = None) -> bool:
        """Call only after the analysis row is committed. True if queued."""
        try:
            # Publishing blocks (broker I/O), so it runs in a worker thread.
            await anyio.to_thread.run_sync(
                partial(self._queue.enqueue, analysis_id, request_id=request_id)
            )
            return True
        except QueueUnavailableError as error:
            logger.warning(
                "ai analysis not queued",
                extra={
                    "analysisId": str(analysis_id),
                    "requestId": request_id,
                    "errorType": str(error),
                },
            )
        try:
            async with self._database.session() as session:
                await mark_not_queued(session, analysis_id)
        except Exception as error:
            logger.error(
                "ai analysis state not saved",
                extra={"analysisId": str(analysis_id), "errorType": type(error).__name__},
            )
        return False
