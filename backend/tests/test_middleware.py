import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import make_settings


def request_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == "request completed"]


def test_logs_one_line_per_request_without_query_string(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.request")

    response = client.get("/api/v1/health?token=abc123")

    [record] = request_logs(caplog)
    assert record.requestId == response.headers["X-Request-Id"]  # type: ignore[attr-defined]
    assert record.method == "GET"  # type: ignore[attr-defined]
    assert record.path == "/api/v1/health"  # type: ignore[attr-defined]
    assert record.status == 200  # type: ignore[attr-defined]
    assert record.durationMs >= 0  # type: ignore[attr-defined]
    assert not hasattr(record, "errorCode")
    assert "abc123" not in caplog.text


def test_error_responses_log_the_error_code(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.request")

    client.get("/api/v1/missing")

    [record] = request_logs(caplog)
    assert record.status == 404  # type: ignore[attr-defined]
    assert record.errorCode == "NOT_FOUND"  # type: ignore[attr-defined]


def test_unexpected_error_is_logged_with_request_id(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    @app.get("/test/crash")
    async def crash() -> None:
        raise RuntimeError("boom")

    caplog.set_level(logging.INFO)
    with TestClient(app) as client:
        response = client.get("/test/crash")

    request_id = response.headers["X-Request-Id"]
    [error] = [r for r in caplog.records if r.getMessage() == "unhandled error"]
    assert error.requestId == request_id  # type: ignore[attr-defined]
    assert error.exc_info is not None
    [record] = request_logs(caplog)
    assert record.status == 500  # type: ignore[attr-defined]
    assert record.errorCode == "INTERNAL_ERROR"  # type: ignore[attr-defined]


def test_cors_preflight_allows_configured_origin_only() -> None:
    from app.main import create_app

    app = create_app(make_settings(cors_origins="http://localhost:5173"))
    with TestClient(app) as client:
        allowed = client.options(
            "/api/v1/health",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        denied = client.options(
            "/api/v1/health",
            headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
        )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "X-Request-Id" in allowed.headers
    assert "access-control-allow-origin" not in denied.headers


def test_cors_exposes_request_id_header(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    assert "x-request-id" in response.headers["access-control-expose-headers"].lower()
