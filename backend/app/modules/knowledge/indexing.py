"""Indexing a knowledge document: chunks and their embeddings.

Each request for indexing gives the document a new `index_job_id` and status
PENDING; the worker gets that job id. `run_indexing` moves the document
PENDING → RUNNING → READY/FAILED in two short transactions around the embedding
calls, and only while the document still holds the same job id, so a job that
runs twice, or after its document was deleted or re-queued, changes nothing.

A document's text never changes, so only a failure, an abandoned job or a new
embedding model calls for re-indexing.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.errors import ConflictError, NotFoundError
from app.infrastructure.database import Database
from app.infrastructure.llm import EmbeddingClient, EmbeddingRequest, LlmError, LlmErrorCode
from app.modules.knowledge.chunking import Chunk, chunk_text
from app.modules.knowledge.models import (
    IndexErrorCode,
    IndexStatus,
    KnowledgeChunk,
    KnowledgeDocument,
)

logger = logging.getLogger("app.knowledge")

OPERATION = "knowledge.embed_chunks"
# A PENDING or RUNNING job older than this is treated as lost (worker stopped or
# crashed) and may be replaced by a new request.
STALE_AFTER = timedelta(minutes=15)
# Chunks per embedding request (the adapter batches further if it needs to).
EMBED_BATCH = 64


def _now() -> datetime:
    return datetime.now(UTC)


def _active_since(document: KnowledgeDocument) -> datetime:
    return document.index_started_at or document.index_requested_at


def _keep_updated_at(document: KnowledgeDocument) -> None:
    """Indexing changes no content: write updated_at back unchanged instead of
    letting its onupdate default move it."""
    flag_modified(document, "updated_at")


def _fail(document: KnowledgeDocument, code: str) -> None:
    """chunk_count and indexed_at keep describing the last successful run."""
    document.index_status = IndexStatus.FAILED
    document.index_error_code = code
    _keep_updated_at(document)


async def request_index(
    session: AsyncSession,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> KnowledgeDocument:
    """Queue a new indexing run (staff only; the route checks). 409
    INDEX_IN_PROGRESS while a recent run is pending or running; a stale one is
    marked abandoned and replaced. The caller dispatches after the commit."""
    now = now or _now()
    document = await session.scalar(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.id == document_id,
        )
        .with_for_update()
    )
    if document is None:
        raise NotFoundError("Knowledge document not found.", code="KNOWLEDGE_DOCUMENT_NOT_FOUND")
    if document.index_status in (IndexStatus.PENDING, IndexStatus.RUNNING):
        if _active_since(document) > now - STALE_AFTER:
            raise ConflictError("INDEX_IN_PROGRESS", "This document is already being indexed.")
        logger.warning(
            "knowledge index abandoned",
            extra={"documentId": str(document.id), "organizationId": str(organization_id)},
        )
    document.index_status = IndexStatus.PENDING
    document.index_job_id = uuid.uuid4()
    document.index_error_code = None
    document.index_requested_at = now
    document.index_started_at = None
    _keep_updated_at(document)
    await session.flush()
    return document


async def mark_not_queued(session: AsyncSession, job_id: uuid.UUID) -> None:
    document = await _by_job(session, job_id)
    if document is not None and document.index_status is IndexStatus.PENDING:
        _fail(document, IndexErrorCode.QUEUE_UNAVAILABLE)


async def _by_job(session: AsyncSession, job_id: uuid.UUID) -> KnowledgeDocument | None:
    return await session.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.index_job_id == job_id).with_for_update()
    )


# --- worker --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Embedded:
    chunks: list[Chunk]
    vectors: list[tuple[float, ...]]


async def _embed(
    embedder: EmbeddingClient, chunks: list[Chunk], request_id: str | None
) -> _Embedded:
    vectors: list[tuple[float, ...]] = []
    for first in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[first : first + EMBED_BATCH]
        result = await embedder.embed(
            EmbeddingRequest(
                operation=OPERATION,
                texts=tuple(chunk.text for chunk in batch),
                request_id=request_id,
            )
        )
        if len(result.vectors) != len(batch) or (vectors and result.dimensions != len(vectors[0])):
            raise LlmError(LlmErrorCode.INVALID_OUTPUT)
        vectors.extend(result.vectors)
    return _Embedded(chunks, vectors)


async def run_indexing(
    database: Database,
    embedder: EmbeddingClient,
    job_id: uuid.UUID,
    *,
    request_id: str | None = None,
) -> IndexStatus | None:
    """Run one queued indexing job. Returns the final status, or None when there
    was nothing to do (unknown job, already started, or replaced meanwhile)."""
    async with database.session() as session:
        document = await _by_job(session, job_id)
        if document is None or document.index_status is not IndexStatus.PENDING:
            _log(job_id, None, None, "skipped", request_id=request_id)
            return None
        document_id = document.id
        organization_id = document.organization_id
        document.index_status = IndexStatus.RUNNING
        document.index_started_at = _now()
        document.index_model = embedder.model
        _keep_updated_at(document)
        text = document.text

    error_code: str | None = None
    embedded: _Embedded | None = None
    try:
        embedded = await _embed(embedder, chunk_text(text), request_id)
    except LlmError as error:
        error_code = error.code.value
    except Exception as error:
        # A bug, not a provider failure: record it, never the message.
        logger.error(
            "knowledge index crashed",
            extra={"documentId": str(document_id), "errorType": type(error).__name__},
        )
        error_code = IndexErrorCode.INTERNAL_ERROR

    async with database.session() as session:
        document = await _by_job(session, job_id)
        if document is None or document.index_status is not IndexStatus.RUNNING:
            # Deleted, or replaced as abandoned meanwhile.
            _log(job_id, document_id, organization_id, "discarded", request_id=request_id)
            return None
        if embedded is None:
            code = error_code or IndexErrorCode.INTERNAL_ERROR
            # Earlier chunks (if any) stay: the text has not changed, and
            # retrieval only uses chunks of the configured embedding model.
            _fail(document, code)
            _log(job_id, document_id, organization_id, "failed", code, request_id)
            return IndexStatus.FAILED
        await _replace_chunks(session, document, embedded, embedder.model)
        document.index_status = IndexStatus.READY
        document.index_error_code = None
        document.chunk_count = len(embedded.chunks)
        document.indexed_at = _now()
        _keep_updated_at(document)
        _log(job_id, document_id, organization_id, "succeeded", request_id=request_id)
        return IndexStatus.READY


async def _replace_chunks(
    session: AsyncSession, document: KnowledgeDocument, embedded: _Embedded, model: str
) -> None:
    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
    if not embedded.chunks:
        return
    await session.execute(
        insert(KnowledgeChunk),
        [
            {
                "organization_id": document.organization_id,
                "document_id": document.id,
                "chunk_index": chunk.index,
                "text": chunk.text,
                "char_start": chunk.start,
                "char_end": chunk.end,
                "embedding": vector,
                "embedding_model": model,
            }
            for chunk, vector in zip(embedded.chunks, embedded.vectors, strict=True)
        ],
    )


def _log(
    job_id: uuid.UUID,
    document_id: uuid.UUID | None,
    organization_id: uuid.UUID | None,
    outcome: str,
    error_code: str | None = None,
    request_id: str | None = None,
) -> None:
    logger.log(
        logging.WARNING if outcome == "failed" else logging.INFO,
        "knowledge index finished",
        extra={
            "jobId": str(job_id),
            "documentId": None if document_id is None else str(document_id),
            "organizationId": None if organization_id is None else str(organization_id),
            "outcome": outcome,
            "errorCode": error_code,
            "requestId": request_id,
        },
    )
