"""Hands analyses to the background worker; Celery implements it in production."""

import uuid
from typing import Protocol

from app.infrastructure.tasks import QueueUnavailableError

__all__ = ["AnalysisQueue", "QueueUnavailableError"]


class AnalysisQueue(Protocol):
    def enqueue(self, analysis_id: uuid.UUID, *, request_id: str | None = None) -> None:
        """Queue one analysis job. Blocking; raises QueueUnavailableError."""
        ...

    def close(self) -> None: ...
