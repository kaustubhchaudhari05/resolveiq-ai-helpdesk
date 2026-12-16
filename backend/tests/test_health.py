import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeDependency, make_app


def get_health(
    database: FakeDependency, redis: FakeDependency, **settings: Any
) -> tuple[int, dict[str, object]]:
    with TestClient(make_app(database=database, redis=redis, **settings)) as client:
        response = client.get("/api/v1/health")
    return response.status_code, response.json()


def test_health_ok_when_dependencies_respond() -> None:
    database, redis = FakeDependency(), FakeDependency()

    status, body = get_health(database, redis)

    assert status == 200
    assert body == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
    assert database.pings == 1
    assert redis.pings == 1


@pytest.mark.parametrize(
    ("database_fails", "redis_fails", "expected"),
    [
        (True, False, {"database": "unavailable", "redis": "ok"}),
        (False, True, {"database": "ok", "redis": "unavailable"}),
        (True, True, {"database": "unavailable", "redis": "unavailable"}),
    ],
)
def test_health_503_when_a_dependency_fails(
    database_fails: bool, redis_fails: bool, expected: dict[str, str]
) -> None:
    status, body = get_health(FakeDependency(fail=database_fails), FakeDependency(fail=redis_fails))

    assert status == 503
    assert body == {"status": "error", "checks": expected}


def test_slow_dependency_times_out() -> None:
    status, body = get_health(
        FakeDependency(delay=5), FakeDependency(), health_check_timeout_seconds=0.05
    )

    assert status == 503
    assert body["checks"] == {"database": "unavailable", "redis": "ok"}


def test_failure_is_logged_without_driver_message(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="app.health")

    get_health(FakeDependency(fail=True), FakeDependency())

    [record] = [r for r in caplog.records if r.getMessage() == "dependency unavailable"]
    assert record.dependency == "database"  # type: ignore[attr-defined]
    assert record.errorType == "ConnectionError"  # type: ignore[attr-defined]
    assert "secret" not in caplog.text


def test_dependencies_closed_on_shutdown() -> None:
    database, redis = FakeDependency(), FakeDependency()

    with TestClient(make_app(database=database, redis=redis)):
        assert not database.closed

    assert database.closed
    assert redis.closed


def test_every_response_has_a_server_generated_request_id(client: TestClient) -> None:
    first = client.get("/api/v1/health", headers={"X-Request-Id": "client-chosen"})
    second = client.get("/api/v1/health")

    first_id = first.headers["X-Request-Id"]
    assert first_id != "client-chosen"
    assert uuid.UUID(first_id).version == 4
    assert first_id != second.headers["X-Request-Id"]


def test_docs_available_outside_production(client: TestClient) -> None:
    assert client.get("/api/v1/openapi.json").status_code == 200
