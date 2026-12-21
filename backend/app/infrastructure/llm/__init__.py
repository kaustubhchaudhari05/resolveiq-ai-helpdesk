"""LLM providers behind one small interface (see base.py)."""

from app.infrastructure.llm.base import (
    EmbeddingClient,
    EmbeddingPurpose,
    EmbeddingRequest,
    EmbeddingResult,
    LlmClient,
    LlmError,
    LlmErrorCode,
    StructuredRequest,
    StructuredResult,
)
from app.infrastructure.llm.factory import create_embedding_client, create_llm_client

__all__ = [
    "EmbeddingClient",
    "EmbeddingPurpose",
    "EmbeddingRequest",
    "EmbeddingResult",
    "LlmClient",
    "LlmError",
    "LlmErrorCode",
    "StructuredRequest",
    "StructuredResult",
    "create_embedding_client",
    "create_llm_client",
]
