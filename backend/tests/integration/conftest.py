"""Integration fixtures: the isolated test database and Redis DB 15 in Docker.

Create the test database once with scripts/create-test-db.sql (see README).
Override with TEST_DATABASE_URL / TEST_REDIS_URL. Tests are skipped, not failed,
when the services are unreachable.
"""

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.infrastructure.database import Database
from app.infrastructure.redis import RedisClient
from tests.integration.api_helpers import Api, run_api

# Development-only test role; not a secret (Postgres is bound to 127.0.0.1).
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://resolveiq_test:resolveiq_test@127.0.0.1:5434/resolveiq_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6380/15")

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"

pytestmark = pytest.mark.integration


async def _reachable(dependency: Database | RedisClient) -> bool:
    try:
        await asyncio.wait_for(dependency.ping(), 5)
    except Exception:
        return False
    finally:
        await dependency.close()
    return True


@pytest.fixture(scope="session")
def database_url() -> str:
    if not asyncio.run(_reachable(Database(TEST_DATABASE_URL))):
        pytest.skip("test database unreachable (docker compose up -d; scripts/create-test-db.sql)")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def redis_url() -> str:
    if not asyncio.run(_reachable(RedisClient(TEST_REDIS_URL))):
        pytest.skip("test Redis unreachable (docker compose up -d)")
    return TEST_REDIS_URL


def alembic_config(url: str) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["database_url"] = url
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture
def migrated_database_url(database_url: str) -> Iterator[str]:
    """Test database upgraded to head; downgraded to base afterwards."""
    config = alembic_config(database_url)
    command.upgrade(config, "head")
    try:
        yield database_url
    finally:
        command.downgrade(config, "base")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def api(migrated_database_url: str) -> Iterator[Api]:
    """See tests/integration/api_helpers.py for the users and organizations."""
    yield from run_api(migrated_database_url)
