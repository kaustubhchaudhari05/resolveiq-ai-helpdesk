"""Knowledge search: tenant and visibility filters inside retrieval, embedding
model matching, ranking, relevance threshold, validation and provider failures
(test database, fake embeddings: texts sharing words are similar).

Setup per test: Acme (alice ORG_ADMIN, sam SUPPORT_AGENT, emma EMPLOYEE) and
Globex (oscar ORG_ADMIN); see api_helpers.
"""

import logging
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from app.infrastructure.llm import EmbeddingPurpose, LlmError, LlmErrorCode
from app.infrastructure.llm.fake import FakeEmbeddingClient
from app.modules.knowledge.indexing import run_indexing
from tests.integration.ai_helpers import run
from tests.integration.api_helpers import Api, error_code, run_api

pytestmark = pytest.mark.integration

DOCS = "/knowledge/documents"
SEARCH = "/knowledge/search"
VPN = "How to reset the VPN token. Open the self-service portal and choose Reset token."
PRINTER = "Printer setup on floor two. Replace the toner cartridge from the supply room."
WIFI = "Guest wifi password changes every Monday. Ask reception for the guest wifi code."


def add(
    api: Api,
    url: str,
    text: str,
    *,
    user: str = "alice",
    org: str | None = None,
    visibility: str = "EVERYONE",
    embedder: FakeEmbeddingClient | None = None,
) -> str:
    """Upload and index a document (fake embeddings, the app's model by default)."""
    response = api.call(
        "POST",
        DOCS,
        user,
        org or api.acme,
        files={"file": (f"{uuid.uuid4().hex}.txt", text.encode(), "text/plain")},
        data={"visibility": visibility},
    )
    assert response.status_code == 201, response.text
    job_id = api.index_queue.jobs[-1][0]
    status = run(url, lambda db: run_indexing(db, embedder or FakeEmbeddingClient(), job_id))
    assert status is not None and status.value == "READY"
    return str(response.json()["id"])


def search(
    api: Api, query: str, user: str = "alice", org: str | None = None, **extra: Any
) -> list[dict[str, Any]]:
    response = api.call("POST", SEARCH, user, org or api.acme, json={"query": query, **extra})
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def titles(items: list[dict[str, Any]]) -> list[str]:
    return [item["documentTitle"] for item in items]


# --- results -----------------------------------------------------------------------


def test_best_matching_chunk_comes_first(api: Api, migrated_database_url: str) -> None:
    vpn = add(api, migrated_database_url, VPN)
    add(api, migrated_database_url, PRINTER)

    items = search(api, "reset the VPN token")

    assert items[0]["documentId"] == vpn
    assert set(items[0]) == {
        "documentId",
        "documentTitle",
        "chunkIndex",
        "charStart",
        "charEnd",
        "text",
        "score",
    }
    assert items[0]["text"] == VPN[items[0]["charStart"] : items[0]["charEnd"]]
    assert 0.6 <= items[0]["score"] <= 1
    assert PRINTER not in [item["text"] for item in items]  # below the threshold


def test_question_is_embedded_as_a_query(api: Api, migrated_database_url: str) -> None:
    add(api, migrated_database_url, VPN)
    search(api, "reset the VPN token")

    request = api.embedder.requests[-1]
    assert request.purpose is EmbeddingPurpose.QUERY
    assert request.operation == "knowledge.embed_query"
    assert request.texts == ("reset the VPN token",)


def test_unrelated_question_finds_nothing(api: Api, migrated_database_url: str) -> None:
    add(api, migrated_database_url, VPN)
    assert search(api, "quarterly sales figures") == []


def test_empty_knowledge_base_finds_nothing(api: Api) -> None:
    assert search(api, "reset the VPN token") == []


# --- permissions and tenant scope --------------------------------------------------


def test_employees_never_get_staff_documents(api: Api, migrated_database_url: str) -> None:
    add(api, migrated_database_url, VPN, visibility="STAFF")
    add(api, migrated_database_url, VPN + " Ask the service desk.", visibility="EVERYONE")

    staff = search(api, "reset the VPN token", user="sam")
    employee = search(api, "reset the VPN token", user="emma")

    assert len(staff) == 2
    assert len(employee) == 1
    assert "service desk" in employee[0]["text"]


def test_visibility_change_applies_at_once(api: Api, migrated_database_url: str) -> None:
    document_id = add(api, migrated_database_url, VPN, visibility="STAFF")
    assert search(api, "reset the VPN token", user="emma") == []

    patched = api.call(
        "PATCH", f"{DOCS}/{document_id}", "alice", api.acme, json={"visibility": "EVERYONE"}
    )
    assert patched.status_code == 200

    assert [i["documentId"] for i in search(api, "reset the VPN token", user="emma")] == [
        document_id
    ]


def test_other_organizations_documents_are_never_found(
    api: Api, migrated_database_url: str
) -> None:
    acme = add(api, migrated_database_url, VPN)
    globex = add(api, migrated_database_url, VPN + " Globex only.", user="oscar", org=api.globex)

    assert [i["documentId"] for i in search(api, "reset the VPN token")] == [acme]
    assert [i["documentId"] for i in search(api, "reset the VPN token", "oscar", api.globex)] == [
        globex
    ]


def test_deleted_documents_are_never_found(api: Api, migrated_database_url: str) -> None:
    document_id = add(api, migrated_database_url, VPN)
    assert api.call("DELETE", f"{DOCS}/{document_id}", "alice", api.acme).status_code == 204

    assert search(api, "reset the VPN token") == []


def test_chunks_of_another_embedding_model_are_ignored(
    api: Api, migrated_database_url: str
) -> None:
    add(api, migrated_database_url, VPN, embedder=FakeEmbeddingClient(model="old-model"))

    assert search(api, "reset the VPN token") == []


def test_search_needs_membership(api: Api) -> None:
    response = api.call("POST", SEARCH, "oscar", api.acme, json={"query": "vpn"})
    assert response.status_code == 403


def test_search_needs_authentication(api: Api) -> None:
    response = api.client.post(
        f"/api/v1{SEARCH}", json={"query": "vpn"}, headers={"X-Organization-Id": api.acme}
    )
    assert response.status_code == 401


# --- ranking and limits ------------------------------------------------------------


@pytest.fixture
def api_without_threshold(migrated_database_url: str) -> Iterator[Api]:
    yield from run_api(migrated_database_url, ai_retrieval_min_score=-1.0)


def test_ranking_is_deterministic_and_limited(
    api_without_threshold: Api, migrated_database_url: str
) -> None:
    api = api_without_threshold
    for text in (VPN, PRINTER, WIFI, VPN + " Second copy.", PRINTER + " Floor three."):
        add(api, migrated_database_url, text)

    default = search(api, "reset the VPN token")
    two = search(api, "reset the VPN token", limit=2)

    assert len(default) == 5
    assert two == default[:2]
    assert search(api, "reset the VPN token") == default
    scores = [item["score"] for item in default]
    assert scores == sorted(scores, reverse=True)
    assert all("VPN" in item["text"] for item in two)


# --- validation and failures --------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"query": "   "},
        {"query": "x" * 1001},
        {"query": "vpn", "limit": 0},
        {"query": "vpn", "limit": 21},
        {"query": "vpn", "organizationId": str(uuid.uuid4())},
        {},
    ],
)
def test_invalid_search_requests(api: Api, body: dict[str, Any]) -> None:
    response = api.call("POST", SEARCH, "alice", api.acme, json=body)

    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"
    assert api.embedder.requests == []


def test_provider_failure_is_a_stable_503(
    api: Api, migrated_database_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    add(api, migrated_database_url, VPN)
    api.embedder.fail_with = LlmError(LlmErrorCode.TIMEOUT, "upstream said: secret detail")

    response = api.call("POST", SEARCH, "alice", api.acme, json={"query": "reset VPN"})

    assert response.status_code == 503
    assert error_code(response) == "AI_UNAVAILABLE"
    assert "secret detail" not in response.text
    failed = [r for r in caplog.records if r.getMessage() == "knowledge search failed"]
    assert [getattr(r, "errorCode", None) for r in failed] == ["LLM_TIMEOUT"]


def test_search_logs_never_contain_the_question_or_text(
    api: Api, migrated_database_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    add(api, migrated_database_url, VPN)
    search(api, "reset the VPN token please")

    completed = [r for r in caplog.records if r.getMessage() == "knowledge search completed"]
    assert [getattr(r, "results", None) for r in completed] == [1]
    for record in caplog.records:
        logged = f"{record.getMessage()} {record.__dict__}"
        assert "VPN token please" not in logged
        assert "self-service portal" not in logged
