import asyncio
import uuid
from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings, load_settings
from app.core.security import TokenValidator
from app.infrastructure.tasks import QueueUnavailableError
from app.main import create_app
from app.modules.realtime.bus import InMemoryEventBus
from tests.auth_helpers import TEST_AUDIENCE, TEST_ISSUER, make_validator

# Never connected to: unit tests use FakeDependency instead.
UNUSED_DATABASE_URL = "postgresql+asyncpg://unused:unused@127.0.0.1:1/unused"


def make_settings(**overrides: object) -> Settings:
    """Test settings that never read backend/.env."""
    values: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "database_url": UNUSED_DATABASE_URL,
        "oidc_issuer": TEST_ISSUER,
        "oidc_audience": TEST_AUDIENCE,
    }
    values.update(overrides)
    return load_settings(**values)


class FakeDependency:
    """Stands in for Database / RedisClient in unit tests."""

    def __init__(self, *, fail: bool = False, delay: float = 0.0) -> None:
        self.fail = fail
        self.delay = delay
        self.pings = 0
        self.closed = False

    async def ping(self) -> None:
        self.pings += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("connection refused to secret-host as secret-user")

    async def close(self) -> None:
        self.closed = True


class RecordingQueue:
    """Stands in for a Celery queue (analysis or indexing): records job ids
    instead of publishing them."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.jobs: list[tuple[uuid.UUID, str | None]] = []
        self.closed = False

    def enqueue(self, analysis_id: uuid.UUID, *, request_id: str | None = None) -> None:
        if self.fail:
            raise QueueUnavailableError("ConnectionError")
        self.jobs.append((analysis_id, request_id))

    def close(self) -> None:
        self.closed = True


def make_app(
    *,
    database: FakeDependency | None = None,
    redis: FakeDependency | None = None,
    token_validator: TokenValidator | None = None,
    analysis_queue: RecordingQueue | None = None,
    index_queue: RecordingQueue | None = None,
    event_bus: InMemoryEventBus | None = None,
    **settings_overrides: object,
) -> FastAPI:
    return create_app(
        make_settings(**settings_overrides),
        database=database or FakeDependency(),
        redis=redis or FakeDependency(),
        token_validator=token_validator or make_validator(),
        analysis_queue=analysis_queue or RecordingQueue(),
        index_queue=index_queue or RecordingQueue(),
        event_bus=event_bus or InMemoryEventBus(),
    )


class NetworkDisabledError(RuntimeError):
    """A test tried to reach a real server over HTTP."""


@pytest.fixture(autouse=True)
def _block_real_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may call a real LLM, Keycloak or website: httpx's network transports
    refuse. Tests use httpx.MockTransport or the ASGI app instead."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise NetworkDisabledError("real HTTP requests are disabled in tests")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(
        settings,
        database=FakeDependency(),
        redis=FakeDependency(),
        token_validator=make_validator(),
        analysis_queue=RecordingQueue(),
        index_queue=RecordingQueue(),
        event_bus=InMemoryEventBus(),
    )


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
