"""One log line per LLM call: what ran and how it went, never what was said."""

import logging
from typing import Any

from app.infrastructure.llm.base import EmbeddingRequest, LlmErrorCode, StructuredRequest

logger = logging.getLogger("app.llm")


def log_llm_call(
    request: StructuredRequest[Any],
    *,
    provider: str,
    model: str,
    duration_ms: int,
    attempts: int,
    error_code: LlmErrorCode | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> None:
    """Logs metadata only. Instructions, content and model output are never logged."""
    fields: dict[str, object] = {
        "operation": request.operation,
        "provider": provider,
        "model": model,
        "outcome": "error" if error_code else "ok",
        "durationMs": duration_ms,
        "attempts": attempts,
        "inputChars": len(request.content),
    }
    if request.request_id:
        fields["requestId"] = request.request_id
    if error_code:
        fields["errorCode"] = error_code.value
    if input_tokens is not None:
        fields["inputTokens"] = input_tokens
    if output_tokens is not None:
        fields["outputTokens"] = output_tokens
    level = logging.WARNING if error_code else logging.INFO
    logger.log(level, "llm call completed", extra=fields)


def log_embedding_call(
    request: EmbeddingRequest,
    *,
    provider: str,
    model: str,
    duration_ms: int,
    attempts: int,
    error_code: LlmErrorCode | None = None,
    dimensions: int | None = None,
    input_tokens: int | None = None,
) -> None:
    """Logs metadata only, never the texts or the vectors."""
    fields: dict[str, object] = {
        "operation": request.operation,
        "provider": provider,
        "model": model,
        "outcome": "error" if error_code else "ok",
        "durationMs": duration_ms,
        "attempts": attempts,
        "inputCount": len(request.texts),
        "inputChars": sum(len(text) for text in request.texts),
    }
    if request.request_id:
        fields["requestId"] = request.request_id
    if error_code:
        fields["errorCode"] = error_code.value
    if dimensions is not None:
        fields["dimensions"] = dimensions
    if input_tokens is not None:
        fields["inputTokens"] = input_tokens
    level = logging.WARNING if error_code else logging.INFO
    logger.log(level, "embedding call completed", extra=fields)
