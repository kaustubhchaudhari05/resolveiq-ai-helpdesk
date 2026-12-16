"""get_current_principal: Bearer header handling and error responses."""

import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies.auth import CurrentPrincipal
from tests.auth_helpers import StaticKeySource, make_token, make_validator
from tests.conftest import make_app
from tests.test_errors import assert_error_shape


def add_protected_route(app: FastAPI) -> None:
    @app.get("/test/protected")
    async def protected(principal: CurrentPrincipal) -> dict[str, object]:
        return {"subject": principal.subject, "superAdmin": principal.is_super_admin}


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = make_app()
    add_protected_route(app)
    with TestClient(app) as test_client:
        yield test_client


def test_valid_token_reaches_the_route(client: TestClient) -> None:
    response = client.get("/test/protected", headers={"Authorization": f"Bearer {make_token()}"})

    assert response.status_code == 200
    assert response.json() == {
        "subject": "3fbd1a0d-2022-4dd8-928f-a6aa427d6f3a",
        "superAdmin": False,
    }


def test_scheme_is_case_insensitive(client: TestClient) -> None:
    response = client.get("/test/protected", headers={"Authorization": f"bearer {make_token()}"})
    assert response.status_code == 200


def test_missing_header_is_401(client: TestClient) -> None:
    response = client.get("/test/protected")

    body = assert_error_shape(response, 401, "UNAUTHENTICATED")
    assert body["error"]["message"] == "Authentication is required."
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("header", ["Basic dXNlcjpwYXNz", "Bearer", "Bearer   ", "token"])
def test_wrong_scheme_or_empty_token_is_401(client: TestClient, header: str) -> None:
    response = client.get("/test/protected", headers={"Authorization": header})

    assert_error_shape(response, 401, "UNAUTHENTICATED")


def test_invalid_token_is_401_without_details(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.auth")
    token = make_token(aud=["account"])

    response = client.get("/test/protected", headers={"Authorization": f"Bearer {token}"})

    body = assert_error_shape(response, 401, "INVALID_TOKEN")
    assert "details" not in body["error"]
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    # The reason is logged for diagnosis; the token never is.
    rejected = [r for r in caplog.records if r.getMessage() == "token rejected"]
    assert [getattr(r, "reason", None) for r in rejected] == ["wrong_audience"]
    assert getattr(rejected[0], "requestId", None) == response.headers["X-Request-Id"]
    assert token not in caplog.text
    assert token.split(".")[2] not in caplog.text


def test_expired_token_is_401(client: TestClient) -> None:
    token = make_token(iat=1, exp=2)

    response = client.get("/test/protected", headers={"Authorization": f"Bearer {token}"})

    assert_error_shape(response, 401, "INVALID_TOKEN")


def test_unreachable_keycloak_is_503() -> None:
    app = make_app(token_validator=make_validator(StaticKeySource(unavailable=True)))
    add_protected_route(app)

    with TestClient(app) as client:
        response = client.get(
            "/test/protected", headers={"Authorization": f"Bearer {make_token()}"}
        )

    assert_error_shape(response, 503, "AUTH_UNAVAILABLE")


def test_health_stays_public(client: TestClient) -> None:
    assert client.get("/api/v1/health").status_code == 200
