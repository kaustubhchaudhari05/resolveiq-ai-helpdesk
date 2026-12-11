import uuid

from fastapi.testclient import TestClient


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["content-type"] == "application/json"


def test_every_response_has_a_server_generated_request_id(client: TestClient) -> None:
    first = client.get("/api/v1/health", headers={"X-Request-Id": "client-chosen"})
    second = client.get("/api/v1/health")

    first_id = first.headers["X-Request-Id"]
    assert first_id != "client-chosen"
    assert uuid.UUID(first_id).version == 4
    assert first_id != second.headers["X-Request-Id"]


def test_docs_available_outside_production(client: TestClient) -> None:
    assert client.get("/api/v1/openapi.json").status_code == 200
