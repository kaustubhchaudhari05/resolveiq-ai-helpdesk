"""Shared API test setup (test database).

Setup per test: super creates Acme (admin alice) and Globex (admin oscar);
alice adds sam (SUPPORT_AGENT) and emma (EMPLOYEE) to Acme.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, cast

from fastapi.testclient import TestClient
from httpx import Response

from app.infrastructure.llm.fake import FakeEmbeddingClient, FakeLlmClient
from app.main import create_app
from app.modules.knowledge import answering, recommending
from app.modules.realtime.bus import InMemoryEventBus
from tests.auth_helpers import make_token, make_validator
from tests.conftest import FakeDependency, RecordingQueue, make_settings

USERS = {
    "super": "00000000-0000-0000-0000-00000000000a",
    "alice": "00000000-0000-0000-0000-000000000001",
    "sam": "00000000-0000-0000-0000-000000000002",
    "emma": "00000000-0000-0000-0000-000000000003",
    "oscar": "00000000-0000-0000-0000-000000000004",
    "nobody": "00000000-0000-0000-0000-000000000005",
}


def token_headers(name: str) -> dict[str, str]:
    roles = ["SUPER_ADMIN"] if name == "super" else []
    token = make_token(
        sub=USERS[name],
        preferred_username=name,
        email=f"{name}@example.test",
        realm_access={"roles": roles},
    )
    return {"Authorization": f"Bearer {token}"}


@dataclass
class Api:
    client: TestClient
    acme: str
    globex: str
    # AI analysis jobs queued by the app (nothing runs them unless a test does).
    queue: RecordingQueue = field(default_factory=RecordingQueue)
    # Knowledge indexing jobs (job ids), likewise.
    index_queue: RecordingQueue = field(default_factory=RecordingQueue)
    # Embeds search questions; set `fail_with` to simulate a provider failure.
    embedder: FakeEmbeddingClient = field(default_factory=FakeEmbeddingClient)
    # Answers knowledge questions (scripted with the fake answer; tests may
    # re-script it and read `requests`).
    llm: FakeLlmClient = field(default_factory=FakeLlmClient)
    # Realtime events published by the app (also delivered to open sockets).
    events: InMemoryEventBus = field(default_factory=InMemoryEventBus)

    def call(
        self, method: str, path: str, user: str, org: str | None = None, **kwargs: Any
    ) -> Response:
        headers = token_headers(user)
        headers.update(kwargs.pop("headers", None) or {})
        if org is not None:
            headers["X-Organization-Id"] = org
        return cast(
            Response, self.client.request(method, f"/api/v1{path}", headers=headers, **kwargs)
        )

    def members(self, user: str, org: str) -> dict[str, dict[str, Any]]:
        response = self.call("GET", "/organization/members", user, org)
        assert response.status_code == 200, response.text
        return {m["username"]: m for m in response.json()["items"]}


def run_api(database_url: str, **settings_overrides: object) -> Iterator[Api]:
    """App on the (migrated) test database with the standard users and organizations."""
    queue = RecordingQueue()
    index_queue = RecordingQueue()
    embedder = FakeEmbeddingClient()
    events = InMemoryEventBus()
    llm = FakeLlmClient(
        {
            answering.OPERATION: answering.fake_answer,
            recommending.OPERATION: recommending.fake_recommendation,
        }
    )
    app = create_app(
        make_settings(database_url=database_url, **settings_overrides),
        redis=FakeDependency(),
        token_validator=make_validator(),
        analysis_queue=queue,
        index_queue=index_queue,
        embedder=embedder,
        llm=llm,
        event_bus=events,
    )
    with TestClient(app) as client:
        api = Api(client, "", "", queue, index_queue, embedder, llm, events)
        for name in USERS:  # users exist after their first request
            assert api.call("GET", "/me", name).status_code == 200
        for name, slug, admin in (("Acme", "acme", "alice"), ("Globex", "globex", "oscar")):
            response = api.call(
                "POST",
                "/organizations",
                "super",
                json={"name": name, "slug": slug, "adminEmail": f"{admin}@example.test"},
            )
            assert response.status_code == 201, response.text
            setattr(api, slug, response.json()["id"])
        for name, role in (("sam", "SUPPORT_AGENT"), ("emma", "EMPLOYEE")):
            response = api.call(
                "POST",
                "/organization/members",
                "alice",
                api.acme,
                json={"email": f"{name}@example.test", "role": role},
            )
            assert response.status_code == 201, response.text
        yield api


def error_code(response: Response) -> str:
    return str(response.json()["error"]["code"])
