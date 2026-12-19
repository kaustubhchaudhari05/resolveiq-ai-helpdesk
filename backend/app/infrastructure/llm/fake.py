"""Scripted LLM for tests and for running without a model (AI_PROVIDER=fake)."""

import time
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.infrastructure.llm.base import (
    LlmError,
    LlmErrorCode,
    StructuredRequest,
    StructuredResult,
)
from app.infrastructure.llm.observability import log_llm_call

T = TypeVar("T", bound=BaseModel)

# A scripted answer: raw data (validated like real model output), an error to
# raise, or a function of the request that returns either.
ScriptedAnswer = Mapping[str, Any] | BaseModel | LlmError
Script = ScriptedAnswer | Callable[[StructuredRequest[Any]], ScriptedAnswer]

FAKE_PROVIDER = "fake"
FAKE_MODEL = "fake-scripted"


class FakeLlmClient:
    """Answers each operation from a script; records every request it receives.

    An operation without a script fails with LLM_NOT_CONFIGURED, so a missing
    script shows up as an error instead of an invented answer.
    """

    def __init__(
        self,
        scripts: Mapping[str, Script] | None = None,
        *,
        max_input_chars: int | None = None,
    ) -> None:
        self._scripts: dict[str, Script] = dict(scripts or {})
        self._max_input_chars = max_input_chars
        self.requests: list[StructuredRequest[Any]] = []
        self.closed = False

    @property
    def provider(self) -> str:
        return FAKE_PROVIDER

    @property
    def model(self) -> str:
        return FAKE_MODEL

    def script(self, operation: str, answer: Script) -> None:
        self._scripts[operation] = answer

    async def generate_structured(self, request: StructuredRequest[T]) -> StructuredResult[T]:
        started = time.perf_counter()
        self.requests.append(request)
        try:
            value = self._answer(request)
        except LlmError as error:
            log_llm_call(
                request,
                provider=self.provider,
                model=self.model,
                duration_ms=_elapsed_ms(started),
                attempts=1,
                error_code=error.code,
            )
            raise
        duration_ms = _elapsed_ms(started)
        log_llm_call(
            request, provider=self.provider, model=self.model, duration_ms=duration_ms, attempts=1
        )
        return StructuredResult(
            value=value, provider=self.provider, model=self.model, duration_ms=duration_ms
        )

    def _answer(self, request: StructuredRequest[T]) -> T:
        if self._max_input_chars is not None and len(request.content) > self._max_input_chars:
            raise LlmError(LlmErrorCode.INPUT_TOO_LARGE)
        script = self._scripts.get(request.operation)
        if script is None:
            raise LlmError(
                LlmErrorCode.NOT_CONFIGURED, f"no scripted answer for {request.operation}"
            )
        answer = script(request) if callable(script) else script
        if isinstance(answer, LlmError):
            raise answer
        data = answer.model_dump() if isinstance(answer, BaseModel) else answer
        try:
            return request.schema.model_validate(data)
        except ValidationError:
            raise LlmError(LlmErrorCode.INVALID_OUTPUT) from None

    async def aclose(self) -> None:
        self.closed = True


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
