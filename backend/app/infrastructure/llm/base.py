"""The provider-neutral LLM interface.

Business code asks for a structured result and gets a validated Pydantic object
back. Which model produced it, and how, stays inside the adapters.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class StructuredRequest(Generic[T]):
    """One structured generation.

    `instructions` are trusted text written by the application. `content` is
    untrusted data (ticket text, documents) and is sent separately, so an
    adapter never mixes the two into one instruction string.
    """

    # Short stable name for logs and metrics, e.g. "ticket.classify".
    operation: str
    instructions: str
    content: str
    schema: type[T]
    # Overrides AI_MAX_OUTPUT_TOKENS for this call.
    max_output_tokens: int | None = None
    # Correlates the call with the HTTP request or job that caused it.
    request_id: str | None = None


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    provider: str
    model: str
    duration_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class LlmErrorCode(StrEnum):
    """Stable codes; provider messages never leave the adapter."""

    NOT_CONFIGURED = "LLM_NOT_CONFIGURED"
    INPUT_TOO_LARGE = "LLM_INPUT_TOO_LARGE"
    TIMEOUT = "LLM_TIMEOUT"
    RATE_LIMITED = "LLM_RATE_LIMITED"
    UNAVAILABLE = "LLM_UNAVAILABLE"
    INVALID_OUTPUT = "LLM_INVALID_OUTPUT"


# Worth another attempt: the same request may succeed a moment later.
RETRYABLE = frozenset({LlmErrorCode.TIMEOUT, LlmErrorCode.RATE_LIMITED, LlmErrorCode.UNAVAILABLE})


class LlmError(Exception):
    """An LLM call failed. `str(error)` is a safe, generic description."""

    def __init__(self, code: LlmErrorCode, message: str | None = None) -> None:
        super().__init__(message or code.value)
        self.code = code

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE


class LlmClient(Protocol):
    @property
    def provider(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def generate_structured(self, request: StructuredRequest[T]) -> StructuredResult[T]:
        """Return output validated against `request.schema`, or raise LlmError."""
        ...

    async def aclose(self) -> None: ...
