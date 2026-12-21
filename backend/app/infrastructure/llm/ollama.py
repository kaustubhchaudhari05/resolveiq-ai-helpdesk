"""Adapters for local open-source models served by Ollama.

Structured output (POST /api/chat): the Pydantic schema is sent as `format`, so
Ollama constrains generation to JSON of that shape; the answer is still validated
here, because model output is untrusted.

Embeddings (POST /api/embed): batches of texts; input is never truncated, and
the vectors are validated before use.
"""

import asyncio
import json
import math
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.infrastructure.llm.base import (
    EmbeddingPurpose,
    EmbeddingRequest,
    EmbeddingResult,
    LlmError,
    LlmErrorCode,
    StructuredRequest,
    StructuredResult,
    check_vectors,
)
from app.infrastructure.llm.observability import log_embedding_call, log_llm_call

T = TypeVar("T", bound=BaseModel)

OLLAMA_PROVIDER = "ollama"
CONNECT_TIMEOUT_SECONDS = 5.0
# Retry backoff: 1 s, 2 s, 4 s … (capped), plus up to 25 % jitter.
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 8.0
# Context window sizing. Ollama silently drops input beyond num_ctx, so the
# window is sized from the input (≈ 3 characters per token, conservatively).
CHARS_PER_TOKEN = 3
MIN_CONTEXT_TOKENS = 4096
MAX_CONTEXT_TOKENS = 32_768
CONTEXT_STEP_TOKENS = 1024
CONTEXT_MARGIN_TOKENS = 256

Sleep = Callable[[float], Awaitable[None]]


def context_tokens(instructions: str, content: str, max_output_tokens: int) -> int:
    """Context window for one call: estimated input + output + margin, rounded up."""
    estimate = (
        math.ceil((len(instructions) + len(content)) / CHARS_PER_TOKEN)
        + max_output_tokens
        + CONTEXT_MARGIN_TOKENS
    )
    rounded = math.ceil(estimate / CONTEXT_STEP_TOKENS) * CONTEXT_STEP_TOKENS
    return max(MIN_CONTEXT_TOKENS, min(MAX_CONTEXT_TOKENS, rounded))


def backoff_seconds(attempt: int) -> float:
    """Delay before retry number `attempt` (1-based)."""
    delay: float = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * 2.0 ** (attempt - 1))
    return delay * (1 + random.uniform(0, 0.25))  # noqa: S311 - jitter, not security


class OllamaClient:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        max_input_chars: int,
        max_retries: int,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._max_input_chars = max_input_chars
        self._max_retries = max_retries
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
            transport=transport,
        )

    @property
    def provider(self) -> str:
        return OLLAMA_PROVIDER

    @property
    def model(self) -> str:
        return self._model

    async def generate_structured(self, request: StructuredRequest[T]) -> StructuredResult[T]:
        started = time.perf_counter()
        attempts = 0
        try:
            if len(request.content) > self._max_input_chars:
                raise LlmError(LlmErrorCode.INPUT_TOO_LARGE)
            body = self._request_body(request)
            while True:
                attempts += 1
                try:
                    data = await self._post_chat(body)
                    value = _parse_answer(data, request.schema)
                    break
                except LlmError as error:
                    if not error.retryable or attempts > self._max_retries:
                        raise
                    await self._sleep(backoff_seconds(attempts))
        except LlmError as error:
            log_llm_call(
                request,
                provider=self.provider,
                model=self.model,
                duration_ms=_elapsed_ms(started),
                attempts=attempts,
                error_code=error.code,
            )
            raise

        duration_ms = _elapsed_ms(started)
        input_tokens = _optional_int(data.get("prompt_eval_count"))
        output_tokens = _optional_int(data.get("eval_count"))
        log_llm_call(
            request,
            provider=self.provider,
            model=self.model,
            duration_ms=duration_ms,
            attempts=attempts,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        return StructuredResult(
            value=value,
            provider=self.provider,
            model=self.model,
            duration_ms=duration_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _request_body(self, request: StructuredRequest[T]) -> dict[str, Any]:
        max_output = request.max_output_tokens or self._max_output_tokens
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": request.instructions},
                {"role": "user", "content": request.content},
            ],
            "format": request.schema.model_json_schema(),
            "stream": False,
            # Reasoning output is not used, and on a CPU it multiplies the wait.
            "think": False,
            "options": {
                # Same input, same suggestion: easier to review and to test.
                "temperature": 0,
                "num_predict": max_output,
                "num_ctx": context_tokens(request.instructions, request.content, max_output),
            },
        }

    async def _post_chat(self, body: dict[str, Any]) -> dict[str, Any]:
        return await _post_json(self._http, "/api/chat", body)

    async def aclose(self) -> None:
        await self._http.aclose()


async def _post_json(http: httpx.AsyncClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    """POST and return the JSON object, mapping failures to stable error codes."""
    try:
        response = await http.post(path, json=body)
    except httpx.TimeoutException:
        raise LlmError(LlmErrorCode.TIMEOUT) from None
    except httpx.TransportError:
        raise LlmError(LlmErrorCode.UNAVAILABLE) from None

    status = response.status_code
    if status == 429:
        raise LlmError(LlmErrorCode.RATE_LIMITED)
    if status >= 500:
        raise LlmError(LlmErrorCode.UNAVAILABLE)
    if status >= 400:
        # 404: the model has not been pulled. Other 4xx: a request this
        # adapter should not send. Neither improves with a retry.
        raise LlmError(LlmErrorCode.NOT_CONFIGURED, f"provider rejected the request ({status})")
    try:
        data = response.json()
    except ValueError:
        raise LlmError(LlmErrorCode.INVALID_OUTPUT) from None
    if not isinstance(data, dict):
        raise LlmError(LlmErrorCode.INVALID_OUTPUT)
    return data


def _parse_answer(data: dict[str, Any], schema: type[T]) -> T:
    if data.get("done_reason") == "length":
        # Hit num_predict: the JSON is cut off.
        raise LlmError(LlmErrorCode.INVALID_OUTPUT, "output exceeded the token limit")
    message = data.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise LlmError(LlmErrorCode.INVALID_OUTPUT)
    try:
        return schema.model_validate(json.loads(content))
    except (ValueError, ValidationError):
        raise LlmError(LlmErrorCode.INVALID_OUTPUT) from None


class OllamaEmbeddingClient:
    """POST /api/embed in batches of `batch_size` texts, with the same timeout,
    retry and logging rules as the chat adapter."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float,
        max_retries: int,
        batch_size: int = 16,
        query_instruction: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._model = model
        self._max_retries = max_retries
        self._batch_size = batch_size
        self._query_instruction = query_instruction
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
            transport=transport,
        )

    @property
    def provider(self) -> str:
        return OLLAMA_PROVIDER

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        started = time.perf_counter()
        attempts = 0
        vectors: list[tuple[float, ...]] = []
        input_tokens: int | None = 0
        texts = self._texts(request)
        try:
            for first in range(0, len(texts), self._batch_size):
                batch = texts[first : first + self._batch_size]
                batch_vectors, tokens, batch_attempts = await self._embed_batch(batch)
                attempts += batch_attempts
                if vectors and len(batch_vectors[0]) != len(vectors[0]):
                    raise LlmError(LlmErrorCode.INVALID_OUTPUT)
                vectors.extend(batch_vectors)
                input_tokens = (
                    None if tokens is None or input_tokens is None else input_tokens + tokens
                )
        except LlmError as error:
            log_embedding_call(
                request,
                provider=self.provider,
                model=self.model,
                duration_ms=_elapsed_ms(started),
                attempts=max(attempts, 1),
                error_code=error.code,
            )
            raise
        duration_ms = _elapsed_ms(started)
        result = EmbeddingResult(
            vectors=tuple(vectors),
            provider=self.provider,
            model=self.model,
            duration_ms=duration_ms,
            input_tokens=input_tokens if vectors else None,
        )
        log_embedding_call(
            request,
            provider=self.provider,
            model=self.model,
            duration_ms=duration_ms,
            attempts=attempts,
            dimensions=result.dimensions,
            input_tokens=result.input_tokens,
        )
        return result

    def _texts(self, request: EmbeddingRequest) -> tuple[str, ...]:
        if request.purpose is EmbeddingPurpose.QUERY and self._query_instruction:
            # Instruction-tuned embedding models (e.g. Qwen3-Embedding) expect
            # this form for queries; documents are embedded as they are.
            return tuple(
                f"Instruct: {self._query_instruction}\nQuery: {text}" for text in request.texts
            )
        return request.texts

    async def _embed_batch(
        self, texts: tuple[str, ...]
    ) -> tuple[tuple[tuple[float, ...], ...], int | None, int]:
        body = {
            "model": self._model,
            "input": list(texts),
            # Refuse over-long input instead of silently embedding only its start.
            "truncate": False,
        }
        attempts = 0
        while True:
            attempts += 1
            try:
                data = await _post_json(self._http, "/api/embed", body)
                vectors = check_vectors(data.get("embeddings"), len(texts))
                return vectors, _optional_int(data.get("prompt_eval_count")), attempts
            except LlmError as error:
                if not error.retryable or attempts > self._max_retries:
                    raise
                await self._sleep(backoff_seconds(attempts))

    async def aclose(self) -> None:
        await self._http.aclose()


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
