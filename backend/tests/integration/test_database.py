import asyncio

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.infrastructure.database import Database
from app.infrastructure.redis import RedisClient
from app.main import create_app
from tests.auth_helpers import make_validator
from tests.conftest import make_settings
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config("unused")).get_current_head()


async def scalar(url: str, sql: str) -> object:
    database = Database(url)
    try:
        async with database.session() as session:
            return (await session.execute(text(sql))).scalar()
    finally:
        await database.close()


@pytest.mark.anyio
async def test_migrations_enable_pgvector(migrated_database_url: str) -> None:
    url = migrated_database_url

    assert await scalar(url, "SELECT version_num FROM alembic_version") == head_revision()
    assert await scalar(url, "SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    distance = await scalar(url, "SELECT '[1,2,3]'::vector <-> '[1,2,5]'::vector")
    assert distance == pytest.approx(2.0)


# Sync test: Alembic's async env.py starts its own event loop.
def test_downgrade_to_base_and_upgrade_again(migrated_database_url: str) -> None:
    url = migrated_database_url
    config = alembic_config(url)

    command.downgrade(config, "base")
    assert asyncio.run(scalar(url, "SELECT count(*) FROM alembic_version")) == 0

    command.upgrade(config, "head")
    assert asyncio.run(scalar(url, "SELECT version_num FROM alembic_version")) == head_revision()


@pytest.mark.anyio
async def test_session_rolls_back_on_error(database_url: str) -> None:
    database = Database(database_url)
    try:
        with pytest.raises(RuntimeError):
            async with database.session() as session:
                await session.execute(text("CREATE TABLE rollback_probe (id int)"))
                raise RuntimeError("abort")

        async with database.session() as session:
            exists = await session.execute(text("SELECT to_regclass('rollback_probe')"))
            assert exists.scalar() is None
    finally:
        await database.close()


@pytest.mark.anyio
async def test_database_ping(database_url: str) -> None:
    database = Database(database_url)
    try:
        await database.ping()
    finally:
        await database.close()


@pytest.mark.anyio
async def test_redis_ping(redis_url: str) -> None:
    redis = RedisClient(redis_url)
    try:
        await redis.ping()
    finally:
        await redis.close()


@pytest.mark.anyio
async def test_ping_fails_for_unreachable_services() -> None:
    database = Database(
        "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none", connect_timeout_seconds=2
    )
    redis = RedisClient("redis://127.0.0.1:1/0", timeout_seconds=2)
    try:
        with pytest.raises(OSError):
            await database.ping()
        with pytest.raises(Exception, match=r"(?i)connect"):
            await redis.ping()
    finally:
        await database.close()
        await redis.close()


def test_health_with_real_services(database_url: str, redis_url: str) -> None:
    app = create_app(
        make_settings(database_url=database_url, redis_url=redis_url),
        token_validator=make_validator(),
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
