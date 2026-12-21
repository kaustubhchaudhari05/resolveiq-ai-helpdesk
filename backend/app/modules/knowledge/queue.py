"""Hands indexing jobs to the background worker; Celery implements it in production."""

import uuid
from typing import Protocol

from app.infrastructure.tasks import QueueUnavailableError

__all__ = ["IndexQueue", "QueueUnavailableError"]


class IndexQueue(Protocol):
    def enqueue(self, job_id: uuid.UUID, *, request_id: str | None = None) -> None:
        """Queue one indexing job. Blocking; raises QueueUnavailableError."""
        ...

    def close(self) -> None: ...
