"""Celery worker entry point.

Run from backend/ (Windows needs the solo pool):
    celery -A app.worker:celery_app worker --pool solo --loglevel INFO
"""

from typing import Any

from celery.signals import setup_logging

from app.core.config import load_settings
from app.core.logging import configure_logging
from app.jobs import create_worker_app

settings = load_settings()


def _configure_logging(**_: Any) -> None:
    configure_logging(settings.log_level.value)


# With a receiver connected, Celery leaves logging to us (JSON lines like the API).
setup_logging.connect(_configure_logging, weak=False)


celery_app = create_worker_app(settings)
