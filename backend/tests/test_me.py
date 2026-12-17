"""GET /api/v1/me without a database: authentication fails before any query.
Database behaviour is covered in tests/integration/test_users_and_memberships.py."""

from fastapi.testclient import TestClient

from tests.auth_helpers import make_token
from tests.conftest import make_app
from tests.test_errors import assert_error_shape


def test_me_requires_a_token() -> None:
    # The fake database has no session(): reaching it would be a 500, not a 401.
    with TestClient(make_app()) as client:
        response = client.get("/api/v1/me")

    assert_error_shape(response, 401, "UNAUTHENTICATED")


def test_me_rejects_an_invalid_token() -> None:
    with TestClient(make_app()) as client:
        response = client.get(
            "/api/v1/me", headers={"Authorization": f"Bearer {make_token(aud='other')}"}
        )

    assert_error_shape(response, 401, "INVALID_TOKEN")


def test_cors_allows_the_organization_header() -> None:
    with TestClient(make_app()) as client:
        response = client.options(
            "/api/v1/organization",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization, x-organization-id",
            },
        )

    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-organization-id" in allowed
