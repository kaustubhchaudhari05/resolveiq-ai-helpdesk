from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.errors import AppError, NotFoundError


class Payload(BaseModel):
    title: str = Field(min_length=1, max_length=10)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """App with extra routes that raise each kind of error."""

    @app.get("/test/app-error")
    async def app_error() -> None:
        raise AppError(409, "CONFLICT", "Already exists.", {"field": "title"})

    @app.get("/test/not-found")
    async def not_found() -> None:
        raise NotFoundError("Ticket not found.")

    @app.post("/test/validate")
    async def validate(payload: Payload) -> dict[str, str]:
        return {"title": payload.title}

    @app.get("/test/crash")
    async def crash() -> None:
        raise RuntimeError("secret internal detail: password=hunter2")

    with TestClient(app) as test_client:
        yield test_client


def assert_error_shape(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status
    body: dict[str, Any] = response.json()
    assert set(body) == {"error", "requestId"}
    assert body["requestId"] == response.headers["X-Request-Id"]
    assert body["error"]["code"] == code
    assert set(body["error"]) <= {"code", "message", "details"}
    assert isinstance(body["error"]["message"], str)
    return body


def test_app_error_keeps_status_code_and_details(client: TestClient) -> None:
    body = assert_error_shape(client.get("/test/app-error"), 409, "CONFLICT")
    assert body["error"]["message"] == "Already exists."
    assert body["error"]["details"] == {"field": "title"}


def test_not_found_error(client: TestClient) -> None:
    body = assert_error_shape(client.get("/test/not-found"), 404, "NOT_FOUND")
    assert body["error"]["message"] == "Ticket not found."


def test_unknown_route_returns_not_found(client: TestClient) -> None:
    assert_error_shape(client.get("/api/v1/does-not-exist"), 404, "NOT_FOUND")


def test_wrong_method_returns_method_not_allowed(client: TestClient) -> None:
    assert_error_shape(client.delete("/api/v1/health"), 405, "METHOD_NOT_ALLOWED")


def test_validation_error_lists_fields_without_echoing_input(client: TestClient) -> None:
    response = client.post("/test/validate", json={"title": "far-too-long-secret-value"})

    body = assert_error_shape(response, 422, "VALIDATION_ERROR")
    fields = body["error"]["details"]["fields"]
    assert [f["field"] for f in fields] == ["body.title"]
    assert "far-too-long-secret-value" not in response.text


def test_malformed_json_is_a_validation_error(client: TestClient) -> None:
    response = client.post(
        "/test/validate", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert_error_shape(response, 422, "VALIDATION_ERROR")


def test_unexpected_error_is_generic_500(client: TestClient) -> None:
    response = client.get("/test/crash")

    body = assert_error_shape(response, 500, "INTERNAL_ERROR")
    assert body["error"]["message"] == "An unexpected error occurred. Please try again."
    assert "secret" not in response.text
    assert "RuntimeError" not in response.text
