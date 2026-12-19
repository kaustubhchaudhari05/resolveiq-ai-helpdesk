"""LLM interface: fake client, Ollama adapter (mocked transport), factory, settings."""

import json
import logging
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, Field

from app.core.config import AiProvider, ConfigError
from app.infrastructure.llm import (
    LlmError,
    LlmErrorCode,
    StructuredRequest,
    create_llm_client,
)
from app.infrastructure.llm.fake import FakeLlmClient
from app.infrastructure.llm.ollama import (
    MAX_CONTEXT_TOKENS,
    MIN_CONTEXT_TOKENS,
    OllamaClient,
    backoff_seconds,
    context_tokens,
)
from tests.conftest import NetworkDisabledError, make_settings

pytestmark = pytest.mark.anyio

OLLAMA_URL = "http://ollama.test:11434"
MODEL = "test-model:4b"
# Stands in for confidential ticket text: must never appear in logs or errors.
CONFIDENTIAL = "Payroll export for J. Doe fails, account 4711"


class Verdict(BaseModel):
    category: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


def request(content: str = CONFIDENTIAL, **overrides: Any) -> StructuredRequest[Verdict]:
    values: dict[str, Any] = {
        "operation": "test.classify",
        "instructions": "Classify the ticket.",
        "content": content,
        "schema": Verdict,
        "request_id": "req-1",
    }
    values.update(overrides)
    return StructuredRequest(**values)


# --- Fake client -------------------------------------------------------------


async def test_fake_returns_validated_scripted_answer() -> None:
    client = FakeLlmClient({"test.classify": {"category": "EMAIL", "confidence": 0.9}})

    result = await client.generate_structured(request())

    assert result.value == Verdict(category="EMAIL", confidence=0.9)
    assert (result.provider, result.model) == ("fake", "fake-scripted")
    assert client.requests[0].content == CONFIDENTIAL


async def test_fake_script_can_depend_on_the_request() -> None:
    client = FakeLlmClient()
    client.script(
        "test.classify",
        lambda req: {"category": "EMAIL" if "mail" in req.content else "OTHER", "confidence": 1},
    )

    assert (await client.generate_structured(request("mail down"))).value.category == "EMAIL"
    assert (await client.generate_structured(request("printer"))).value.category == "OTHER"


async def test_fake_without_script_is_not_configured() -> None:
    with pytest.raises(LlmError) as raised:
        await FakeLlmClient().generate_structured(request())

    assert raised.value.code is LlmErrorCode.NOT_CONFIGURED


async def test_fake_validates_scripted_output_like_model_output() -> None:
    client = FakeLlmClient({"test.classify": {"category": "", "confidence": 7}})

    with pytest.raises(LlmError) as raised:
        await client.generate_structured(request())

    assert raised.value.code is LlmErrorCode.INVALID_OUTPUT


async def test_fake_raises_scripted_errors_and_enforces_input_limit() -> None:
    client = FakeLlmClient({"test.classify": LlmError(LlmErrorCode.TIMEOUT)}, max_input_chars=10)

    with pytest.raises(LlmError) as too_large:
        await client.generate_structured(request("x" * 11))
    with pytest.raises(LlmError) as scripted:
        await client.generate_structured(request("short"))

    assert too_large.value.code is LlmErrorCode.INPUT_TOO_LARGE
    assert scripted.value.code is LlmErrorCode.TIMEOUT


# --- Ollama adapter ------------------------------------------------------------


class FakeOllama:
    """Answers POST /api/chat from a queue of responses and records request bodies."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.bodies: list[dict[str, Any]] = []

    def handler(self, http_request: httpx.Request) -> httpx.Response:
        assert http_request.method == "POST"
        assert str(http_request.url) == f"{OLLAMA_URL}/api/chat"
        self.bodies.append(json.loads(http_request.content))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def chat_response(content: object, **extra: Any) -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    body = {
        "model": MODEL,
        "message": {"role": "assistant", "content": text},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 120,
        "eval_count": 18,
        **extra,
    }
    return httpx.Response(200, json=body)


GOOD = {"category": "SOFTWARE", "confidence": 0.8}


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def ollama(
    server: FakeOllama, *, max_retries: int = 2, max_input_chars: int = 20_000
) -> tuple[OllamaClient, Sleeps]:
    sleeps = Sleeps()
    client = OllamaClient(
        base_url=OLLAMA_URL,
        model=MODEL,
        timeout_seconds=30,
        max_output_tokens=512,
        max_input_chars=max_input_chars,
        max_retries=max_retries,
        transport=httpx.MockTransport(server.handler),
        sleep=sleeps,
    )
    return client, sleeps


async def test_ollama_sends_schema_and_separates_instructions_from_content() -> None:
    server = FakeOllama(chat_response(GOOD))
    client, _ = ollama(server)

    result = await client.generate_structured(request())

    body = server.bodies[0]
    assert body["model"] == MODEL
    assert body["messages"] == [
        {"role": "system", "content": "Classify the ticket."},
        {"role": "user", "content": CONFIDENTIAL},
    ]
    assert body["format"] == Verdict.model_json_schema()
    assert body["stream"] is False
    assert body["think"] is False
    assert body["options"]["temperature"] == 0
    assert body["options"]["num_predict"] == 512
    assert body["options"]["num_ctx"] == MIN_CONTEXT_TOKENS
    assert result.value == Verdict(category="SOFTWARE", confidence=0.8)
    assert (result.provider, result.model) == ("ollama", MODEL)
    assert (result.input_tokens, result.output_tokens) == (120, 18)


async def test_ollama_per_request_output_limit() -> None:
    server = FakeOllama(chat_response(GOOD))
    client, _ = ollama(server)

    await client.generate_structured(request(max_output_tokens=64))

    assert server.bodies[0]["options"]["num_predict"] == 64


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (httpx.Response(503, json={"error": "secret internal detail"}), LlmErrorCode.UNAVAILABLE),
        (httpx.Response(429), LlmErrorCode.RATE_LIMITED),
        (httpx.ReadTimeout("slow"), LlmErrorCode.TIMEOUT),
        (httpx.ConnectError("refused"), LlmErrorCode.UNAVAILABLE),
    ],
)
async def test_ollama_retries_transient_failures(
    failure: httpx.Response | Exception, code: LlmErrorCode
) -> None:
    server = FakeOllama(failure, chat_response(GOOD))
    client, sleeps = ollama(server)

    result = await client.generate_structured(request())

    assert result.value.category == "SOFTWARE"
    assert len(server.bodies) == 2
    assert len(sleeps.delays) == 1


async def test_ollama_gives_up_after_max_retries_with_a_stable_code() -> None:
    server = FakeOllama(*(httpx.Response(500, text="secret internal detail") for _ in range(3)))
    client, sleeps = ollama(server, max_retries=2)

    with pytest.raises(LlmError) as raised:
        await client.generate_structured(request())

    assert raised.value.code is LlmErrorCode.UNAVAILABLE
    assert "secret" not in str(raised.value)
    assert len(server.bodies) == 3
    assert len(sleeps.delays) == 2
    assert sleeps.delays[0] < sleeps.delays[1]


async def test_ollama_missing_model_is_not_retried() -> None:
    server = FakeOllama(httpx.Response(404, json={"error": f'model "{MODEL}" not found'}))
    client, sleeps = ollama(server)

    with pytest.raises(LlmError) as raised:
        await client.generate_structured(request())

    assert raised.value.code is LlmErrorCode.NOT_CONFIGURED
    assert MODEL not in str(raised.value)
    assert sleeps.delays == []


@pytest.mark.parametrize(
    "response",
    [
        chat_response("not json at all"),
        chat_response({"category": "SOFTWARE"}),  # missing field
        chat_response({"category": "SOFTWARE", "confidence": 3}),  # out of range
        chat_response('{"category": "SOFT', done_reason="length"),  # cut off
        httpx.Response(200, json={"done": True}),  # no message
        httpx.Response(200, text="<html>proxy error</html>"),
        httpx.Response(200, json=["unexpected"]),
    ],
)
async def test_ollama_rejects_invalid_output_without_retrying(response: httpx.Response) -> None:
    server = FakeOllama(response)
    client, sleeps = ollama(server)

    with pytest.raises(LlmError) as raised:
        await client.generate_structured(request())

    assert raised.value.code is LlmErrorCode.INVALID_OUTPUT
    assert sleeps.delays == []


async def test_ollama_refuses_oversized_input_before_calling() -> None:
    server = FakeOllama()
    client, _ = ollama(server, max_input_chars=100)

    with pytest.raises(LlmError) as raised:
        await client.generate_structured(request("x" * 101))

    assert raised.value.code is LlmErrorCode.INPUT_TOO_LARGE
    assert server.bodies == []


async def test_ollama_logs_metadata_but_never_content(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.llm")
    server = FakeOllama(chat_response(GOOD), httpx.Response(404))
    client, _ = ollama(server)

    await client.generate_structured(request())
    with pytest.raises(LlmError):
        await client.generate_structured(request())

    ok, failed = caplog.records
    assert ok.message == "llm call completed"
    assert ok.__dict__["operation"] == "test.classify"
    assert ok.__dict__["provider"] == "ollama"
    assert ok.__dict__["model"] == MODEL
    assert ok.__dict__["outcome"] == "ok"
    assert ok.__dict__["requestId"] == "req-1"
    assert ok.__dict__["inputTokens"] == 120
    assert failed.levelno == logging.WARNING
    assert failed.__dict__["errorCode"] == "LLM_NOT_CONFIGURED"
    logged = " ".join(str(record.__dict__) for record in caplog.records)
    assert CONFIDENTIAL not in logged
    assert "Classify the ticket" not in logged
    assert "SOFTWARE" not in logged


async def test_real_network_is_blocked_in_tests() -> None:
    client = OllamaClient(
        base_url="http://127.0.0.1:11434",
        model=MODEL,
        timeout_seconds=1,
        max_output_tokens=16,
        max_input_chars=100,
        max_retries=0,
    )
    try:
        with pytest.raises(NetworkDisabledError):
            await client.generate_structured(request("hi"))
    finally:
        await client.aclose()


# --- Context window and backoff (pure) -------------------------------------------


def test_context_window_grows_with_input_and_is_bounded() -> None:
    assert context_tokens("i", "short", 512) == MIN_CONTEXT_TOKENS
    medium = context_tokens("i" * 300, "x" * 20_000, 1024)
    assert medium % 1024 == 0
    assert medium >= 20_300 // 3 + 1024
    assert context_tokens("", "x" * 500_000, 1024) == MAX_CONTEXT_TOKENS


def test_backoff_doubles_and_is_capped() -> None:
    assert 1.0 <= backoff_seconds(1) <= 1.25
    assert 2.0 <= backoff_seconds(2) <= 2.5
    assert 8.0 <= backoff_seconds(10) <= 10.0


# --- Factory and settings ---------------------------------------------------------


async def test_factory_defaults_to_fake() -> None:
    client = create_llm_client(make_settings())

    assert client.provider == "fake"
    await client.aclose()


async def test_factory_builds_ollama_from_settings() -> None:
    client = create_llm_client(make_settings(ai_provider="ollama", ai_model="qwen:4b"))

    assert (client.provider, client.model) == ("ollama", "qwen:4b")
    await client.aclose()


def test_real_provider_requires_a_model() -> None:
    with pytest.raises(ConfigError, match="AI_MODEL is required when AI_PROVIDER=ollama"):
        make_settings(ai_provider="ollama", ai_model="  ")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"ai_provider": "openai"}, "AI_PROVIDER"),
        ({"ollama_base_url": "ftp://ollama"}, "OLLAMA_BASE_URL"),
        ({"ai_timeout_seconds": 0}, "AI_TIMEOUT_SECONDS"),
        ({"ai_max_retries": 9}, "AI_MAX_RETRIES"),
    ],
)
def test_invalid_ai_settings_are_reported(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        make_settings(**overrides)


def test_ai_settings_defaults() -> None:
    settings = make_settings()

    assert settings.ai_provider is AiProvider.FAKE
    assert settings.ai_model is None
    assert settings.ollama_base_url == "http://127.0.0.1:11434"
