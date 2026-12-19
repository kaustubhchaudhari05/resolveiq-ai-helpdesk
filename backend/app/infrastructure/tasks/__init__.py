"""Background jobs (Celery + Redis)."""


class QueueUnavailableError(Exception):
    """A job could not be queued (broker down). The message is safe to log."""
