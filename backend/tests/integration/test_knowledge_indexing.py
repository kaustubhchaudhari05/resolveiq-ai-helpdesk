"""Knowledge indexing: the background job (chunks + embeddings in pgvector), the
reindex endpoint, retries and idempotency, failures and tenant scope (test
database, fake embeddings).

Setup per test: Acme (alice ORG_ADMIN, sam SUPPORT_AGENT, emma EMPLOYEE) and
Globex (oscar ORG_ADMIN); see api_helpers.
"""

import logging
import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.infrastructure.database import Database
from app.infrastructure.llm import EmbeddingRequest, EmbeddingResult, LlmError, LlmErrorCode
from app.infrastructure.llm.fake import FakeEmbeddingClient, fake_embedding
from app.infrastructure.tasks.celery_app import INDEX_DOCUMENT_TASK
from app.jobs import create_worker_app
from app.modules.knowledge.indexing import run_indexing
from app.modules.knowledge.models import IndexStatus, KnowledgeChunk
from app.modules.realtime.bus import InMemoryEventBus
from app.modules.realtime.events import EventType
from tests.conftest import make_settings
from tests.integration.ai_helpers import run, sql
from tests.integration.api_helpers import Api, error_code

pytestmark = pytest.mark.integration

DOCS = "/knowledge/documents"
MARKER_WORDS = "Escalation hotline 0800-4711"
GUIDE = (
    "\n\n".join(
        f"Section {n}. "
        + " ".join(
            f"Step {n}.{m}: reset the VPN token on the self-service portal." for m in range(6)
        )
        for n in range(8)
    )
    + f"\n\n{MARKER_WORDS}."
)


def upload(
    api: Api, user: str = "alice", org: str | None = None, data: str = GUIDE, **fields: str
) -> dict[str, Any]:
    response = api.call(
        "POST",
        DOCS,
        user,
        org or api.acme,
        files={"file": ("vpn-guide.txt", data.encode(), "text/plain")},
        data=fields,
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def document(api: Api, document_id: str, user: str = "alice", org: str | None = None) -> Any:
    response = api.call("GET", f"{DOCS}/{document_id}", user, org or api.acme)
    assert response.status_code == 200, response.text
    return response.json()


def last_job(api: Api) -> uuid.UUID:
    return api.index_queue.jobs[-1][0]


def index(url: str, embedder: Any, job_id: uuid.UUID) -> IndexStatus | None:
    return run(url, lambda db: run_indexing(db, embedder, job_id, request_id="job-req"))


def chunks(url: str, document_id: str) -> list[KnowledgeChunk]:
    async def work(database: Database) -> list[KnowledgeChunk]:
        async with database.session() as session:
            rows = await session.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.document_id == uuid.UUID(document_id))
                .order_by(KnowledgeChunk.chunk_index)
            )
            return list(rows)

    return run(url, work)


def reindex(api: Api, document_id: str, user: str = "alice", org: str | None = None) -> Any:
    return api.call("POST", f"{DOCS}/{document_id}/reindex", user, org or api.acme)


def make_stale(url: str, document_id: str) -> None:
    sql(
        url,
        "UPDATE knowledge_documents SET index_requested_at = now() - interval '16 minutes', "
        "index_started_at = NULL WHERE id = :id",
        id=uuid.UUID(document_id),
    )


# --- upload queues indexing ----------------------------------------------------------


def test_upload_queues_indexing(api: Api, migrated_database_url: str) -> None:
    created = upload(api)

    assert (created["indexStatus"], created["indexErrorCode"], created["chunkCount"]) == (
        "PENDING",
        None,
        0,
    )
    assert len(api.index_queue.jobs) == 1
    job_id, request_id = api.index_queue.jobs[0]
    assert request_id is not None
    stored = sql(
        migrated_database_url,
        "SELECT index_job_id FROM knowledge_documents WHERE id = :id",
        id=uuid.UUID(created["id"]),
    )
    assert stored == [(job_id,)]


def test_upload_survives_a_queue_outage(api: Api) -> None:
    api.index_queue.fail = True
    created = upload(api)

    body = document(api, created["id"])
    assert (body["indexStatus"], body["indexErrorCode"]) == ("FAILED", "AI_QUEUE_UNAVAILABLE")
    assert body["text"] == GUIDE


# --- the job -------------------------------------------------------------------------


def test_job_stores_chunks_with_embeddings(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    embedder = FakeEmbeddingClient()

    assert index(migrated_database_url, embedder, last_job(api)) is IndexStatus.READY

    body = document(api, created["id"])
    stored = chunks(migrated_database_url, created["id"])
    assert body["indexStatus"] == "READY"
    assert body["indexErrorCode"] is None
    assert body["chunkCount"] == len(stored) > 1
    assert body["updatedAt"] == created["updatedAt"]  # indexing changes no content
    for position, chunk in enumerate(stored):
        assert chunk.chunk_index == position
        assert chunk.text == GUIDE[chunk.char_start : chunk.char_end]
        assert chunk.organization_id == uuid.UUID(api.acme)
        assert chunk.embedding_model == "fake-embedding"
        assert chunk.embedding == pytest.approx(fake_embedding(chunk.text))
    assert all(r.operation == "knowledge.embed_chunks" for r in embedder.requests)
    assert all(r.request_id == "job-req" for r in embedder.requests)


def test_job_runs_only_once(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    job_id = last_job(api)
    assert index(migrated_database_url, FakeEmbeddingClient(), job_id) is IndexStatus.READY
    first = [c.id for c in chunks(migrated_database_url, created["id"])]

    embedder = FakeEmbeddingClient()
    assert index(migrated_database_url, embedder, job_id) is None

    assert embedder.requests == []
    assert [c.id for c in chunks(migrated_database_url, created["id"])] == first


def test_unknown_job_does_nothing(migrated_database_url: str) -> None:
    assert index(migrated_database_url, FakeEmbeddingClient(), uuid.uuid4()) is None


def test_embedding_failure_is_recorded(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    failing = FakeEmbeddingClient(fail_with=LlmError(LlmErrorCode.UNAVAILABLE))

    assert index(migrated_database_url, failing, last_job(api)) is IndexStatus.FAILED

    body = document(api, created["id"])
    assert (body["indexStatus"], body["indexErrorCode"], body["chunkCount"]) == (
        "FAILED",
        "LLM_UNAVAILABLE",
        0,
    )
    assert chunks(migrated_database_url, created["id"]) == []


def test_unexpected_error_is_recorded_without_its_message(
    api: Api, migrated_database_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(FakeEmbeddingClient):
        async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
            raise RuntimeError(f"bug near {request.texts[0]}")

    created = upload(api)
    assert index(migrated_database_url, Broken(), last_job(api)) is IndexStatus.FAILED

    assert document(api, created["id"])["indexErrorCode"] == "INTERNAL_ERROR"
    assert "Step 0.0" not in caplog.text


def test_failed_reindex_keeps_earlier_chunks(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))
    before = [c.id for c in chunks(migrated_database_url, created["id"])]

    assert reindex(api, created["id"]).status_code == 202
    failing = FakeEmbeddingClient(fail_with=LlmError(LlmErrorCode.TIMEOUT))
    assert index(migrated_database_url, failing, last_job(api)) is IndexStatus.FAILED

    body = document(api, created["id"])
    assert (body["indexStatus"], body["indexErrorCode"]) == ("FAILED", "LLM_TIMEOUT")
    assert body["chunkCount"] == len(before)
    assert [c.id for c in chunks(migrated_database_url, created["id"])] == before


def test_reindex_with_a_new_model_replaces_the_chunks(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))

    assert reindex(api, created["id"]).status_code == 202
    new_model = FakeEmbeddingClient(model="other-model", dimensions=32)
    assert index(migrated_database_url, new_model, last_job(api)) is IndexStatus.READY

    stored = chunks(migrated_database_url, created["id"])
    assert {c.embedding_model for c in stored} == {"other-model"}
    assert {len(c.embedding) for c in stored} == {32}
    assert document(api, created["id"])["chunkCount"] == len(stored)


def test_document_deleted_during_the_job(api: Api, migrated_database_url: str) -> None:
    created = upload(api)

    class DeletesFirst(FakeEmbeddingClient):
        async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
            deleted = api.call("DELETE", f"{DOCS}/{created['id']}", "alice", api.acme)
            assert deleted.status_code == 204
            return await super().embed(request)

    assert index(migrated_database_url, DeletesFirst(), last_job(api)) is None
    assert chunks(migrated_database_url, created["id"]) == []


def test_deleting_a_document_deletes_its_chunks(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))
    assert chunks(migrated_database_url, created["id"])

    assert api.call("DELETE", f"{DOCS}/{created['id']}", "alice", api.acme).status_code == 204

    assert chunks(migrated_database_url, created["id"]) == []


def test_job_logs_metadata_but_never_text(
    api: Api, migrated_database_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    upload(api)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))

    finished = [r for r in caplog.records if r.getMessage() == "knowledge index finished"]
    assert [getattr(r, "outcome", None) for r in finished] == ["succeeded"]
    for record in caplog.records:
        assert MARKER_WORDS not in f"{record.getMessage()} {record.__dict__}"


def test_celery_task_runs_the_job(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    bus = InMemoryEventBus()
    worker = create_worker_app(
        make_settings(database_url=migrated_database_url), new_bus=lambda: bus
    )

    worker.tasks[INDEX_DOCUMENT_TASK].apply(args=[str(last_job(api))]).get()

    body = document(api, created["id"])
    assert body["indexStatus"] == "READY"
    assert body["chunkCount"] > 0

    [event] = bus.published
    assert event.type is EventType.KNOWLEDGE_DOCUMENT_CHANGED
    assert event.payload == {"documentId": created["id"], "indexStatus": "READY"}


# --- reindex endpoint ----------------------------------------------------------------


def test_reindex_is_refused_while_in_progress(api: Api, migrated_database_url: str) -> None:
    created = upload(api)

    response = reindex(api, created["id"])

    assert response.status_code == 409
    assert error_code(response) == "INDEX_IN_PROGRESS"
    assert len(api.index_queue.jobs) == 1


def test_stale_job_is_replaced(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    old_job = last_job(api)
    make_stale(migrated_database_url, created["id"])

    response = reindex(api, created["id"], user="sam")

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["indexStatus"] == "PENDING"
    assert "text" not in body
    new_job = last_job(api)
    assert new_job != old_job
    # The replaced job finds nothing to do; the new one runs.
    assert index(migrated_database_url, FakeEmbeddingClient(), old_job) is None
    assert index(migrated_database_url, FakeEmbeddingClient(), new_job) is IndexStatus.READY
    event = api.events.published[-1]
    assert event.type is EventType.KNOWLEDGE_DOCUMENT_CHANGED
    assert event.payload == {"documentId": created["id"], "indexStatus": "PENDING"}


def test_failed_document_can_be_reindexed(api: Api, migrated_database_url: str) -> None:
    api.index_queue.fail = True
    created = upload(api)
    api.index_queue.fail = False

    response = reindex(api, created["id"])

    assert response.status_code == 202
    assert (response.json()["indexStatus"], response.json()["indexErrorCode"]) == (
        "PENDING",
        None,
    )
    assert index(migrated_database_url, FakeEmbeddingClient(), last_job(api)) is IndexStatus.READY


def test_reindex_with_the_queue_down(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))
    api.index_queue.fail = True

    response = reindex(api, created["id"])

    assert response.status_code == 503
    assert error_code(response) == "AI_QUEUE_UNAVAILABLE"
    body = document(api, created["id"])
    assert (body["indexStatus"], body["indexErrorCode"]) == ("FAILED", "AI_QUEUE_UNAVAILABLE")


def test_reindex_needs_manage_permission(api: Api, migrated_database_url: str) -> None:
    created = upload(api, visibility="EVERYONE")
    make_stale(migrated_database_url, created["id"])

    response = reindex(api, created["id"], user="emma")

    assert response.status_code == 403
    assert len(api.index_queue.jobs) == 1


def test_reindex_is_tenant_scoped(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    make_stale(migrated_database_url, created["id"])

    foreign = reindex(api, created["id"], user="oscar", org=api.globex)
    unknown = reindex(api, str(uuid.uuid4()))

    assert (foreign.status_code, error_code(foreign)) == (404, "KNOWLEDGE_DOCUMENT_NOT_FOUND")
    assert (unknown.status_code, error_code(unknown)) == (404, "KNOWLEDGE_DOCUMENT_NOT_FOUND")
    assert len(api.index_queue.jobs) == 1


def test_reindex_is_not_audited(api: Api, migrated_database_url: str) -> None:
    created = upload(api)
    make_stale(migrated_database_url, created["id"])
    assert reindex(api, created["id"]).status_code == 202

    events = api.call(
        "GET", "/organization/audit-events", "alice", api.acme, params={"targetId": created["id"]}
    ).json()["items"]
    assert [e["action"] for e in events] == ["knowledge_document.uploaded"]


# --- tenant scope in the schema -----------------------------------------------------


def test_chunks_of_each_organization_stay_apart(api: Api, migrated_database_url: str) -> None:
    acme = upload(api)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))
    globex = upload(api, "oscar", api.globex)
    index(migrated_database_url, FakeEmbeddingClient(), last_job(api))

    assert {c.organization_id for c in chunks(migrated_database_url, acme["id"])} == {
        uuid.UUID(api.acme)
    }
    assert {c.organization_id for c in chunks(migrated_database_url, globex["id"])} == {
        uuid.UUID(api.globex)
    }


def test_chunk_organization_must_match_its_document(api: Api, migrated_database_url: str) -> None:
    created = upload(api)

    with pytest.raises(IntegrityError):
        sql(
            migrated_database_url,
            "INSERT INTO knowledge_chunks (organization_id, document_id, chunk_index, text, "
            "char_start, char_end, embedding, embedding_model) VALUES (:org, :doc, 0, 'x', 0, 1, "
            "'[1]', 'fake-embedding')",
            org=uuid.UUID(api.globex),
            doc=uuid.UUID(created["id"]),
        )
