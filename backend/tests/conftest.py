import asyncio
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings, load_settings
from app.main import create_app

# Never connected to: unit tests use FakeDependency instead.
UNUSED_DATABASE_URL = "postgresql+asyncpg://unused:unused@127.0.0.1:1/unused"


def make_settings(**overrides: object) -> Settings:
    """Test settings that never read backend/.env."""
    values: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "database_url": UNUSED_DATABASE_URL,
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


def make_app(
    *,
    database: FakeDependency | None = None,
    redis: FakeDependency | None = None,
    **settings_overrides: object,
) -> FastAPI:
    return create_app(
        make_settings(**settings_overrides),
        database=database or FakeDependency(),
        redis=redis or FakeDependency(),
    )


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings, database=FakeDependency(), redis=FakeDependency())


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
