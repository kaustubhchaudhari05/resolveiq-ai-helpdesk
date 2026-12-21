"""Retrieval of knowledge chunks for a question.

Tenant and permission filters are part of the SQL query itself: only chunks of
the caller's organization, of documents whose visibility the caller may see,
and embedded with the configured model (vectors of different models are not
comparable) are ever ranked. Ranking is by cosine similarity with fixed
tie-breaks, so the same data and question always give the same result.
"""

import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Float, bindparam, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.vector import Vector
from app.infrastructure.llm import EmbeddingClient, EmbeddingPurpose, EmbeddingRequest
from app.modules.knowledge.models import DocumentVisibility, KnowledgeChunk, KnowledgeDocument

logger = logging.getLogger("app.knowledge")

OPERATION = "knowledge.embed_query"
MAX_QUERY_CHARS = 1000
DEFAULT_LIMIT = 5
MAX_LIMIT = 20


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: uuid.UUID
    document_title: str
    chunk_index: int
    char_start: int
    char_end: int
    text: str
    # Cosine similarity to the question, -1..1 (higher is closer).
    score: float


async def embed_query(
    embedder: EmbeddingClient, query: str, *, request_id: str | None = None
) -> tuple[float, ...]:
    """The question's vector. Raises LlmError; call outside a transaction where
    possible (it is a network call)."""
    result = await embedder.embed(
        EmbeddingRequest(
            operation=OPERATION,
            texts=(query,),
            request_id=request_id,
            purpose=EmbeddingPurpose.QUERY,
        )
    )
    return result.vectors[0]


async def search_chunks(
    session: AsyncSession,
    organization_id: uuid.UUID,
    visibilities: Sequence[DocumentVisibility],
    *,
    embedding_model: str,
    query_vector: Sequence[float],
    limit: int = DEFAULT_LIMIT,
    min_score: float,
) -> list[RetrievedChunk]:
    """The `limit` chunks most similar to `query_vector` with a score of at
    least `min_score`, best first (ties: document id, then chunk index)."""
    distance = KnowledgeChunk.embedding.op("<=>", return_type=Float())(
        bindparam("query_vector", list(query_vector), type_=Vector())
    )
    rows = await session.execute(
        select(
            KnowledgeChunk.document_id,
            KnowledgeDocument.title,
            KnowledgeChunk.chunk_index,
            KnowledgeChunk.char_start,
            KnowledgeChunk.char_end,
            KnowledgeChunk.text,
            distance.label("distance"),
        )
        .join(
            KnowledgeDocument,
            (KnowledgeDocument.id == KnowledgeChunk.document_id)
            & (KnowledgeDocument.organization_id == KnowledgeChunk.organization_id),
        )
        .where(
            KnowledgeChunk.organization_id == organization_id,
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.visibility.in_(visibilities),
            KnowledgeChunk.embedding_model == embedding_model,
            # Same model means same dimension; this keeps a stray vector from
            # failing the whole query.
            func.vector_dims(KnowledgeChunk.embedding) == len(query_vector),
            distance <= 1.0 - min_score,
        )
        .order_by(distance, KnowledgeChunk.document_id, KnowledgeChunk.chunk_index)
        .limit(limit)
    )
    return [
        RetrievedChunk(
            document_id=row.document_id,
            document_title=row.title,
            chunk_index=row.chunk_index,
            char_start=row.char_start,
            char_end=row.char_end,
            text=row.text,
            score=1.0 - float(row.distance),
        )
        for row in rows
    ]


async def retrieve(
    session: AsyncSession,
    embedder: EmbeddingClient,
    organization_id: uuid.UUID,
    visibilities: Sequence[DocumentVisibility],
    query: str,
    *,
    limit: int = DEFAULT_LIMIT,
    min_score: float,
    request_id: str | None = None,
) -> list[RetrievedChunk]:
    """Embed the question, then search. Logs counts and durations, never text."""
    started = time.perf_counter()
    vector = await embed_query(embedder, query, request_id=request_id)
    chunks = await search_chunks(
        session,
        organization_id,
        visibilities,
        embedding_model=embedder.model,
        query_vector=vector,
        limit=limit,
        min_score=min_score,
    )
    logger.info(
        "knowledge search completed",
        extra={
            "organizationId": str(organization_id),
            "queryChars": len(query),
            "results": len(chunks),
            "topScore": round(chunks[0].score, 4) if chunks else None,
            "durationMs": round((time.perf_counter() - started) * 1000),
            "requestId": request_id,
        },
    )
    return chunks
