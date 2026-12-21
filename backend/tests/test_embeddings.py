"""Embeddings: fake client, Ollama adapter (mocked transport), validation, factory,
and the pgvector text format."""

import json
import logging
import math
from typing import Any

import httpx
import pytest

from app.core.config import ConfigError
from app.infrastructure.database.vector import from_pgvector_text, to_pgvector_text
from app.infrastructure.llm import EmbeddingPurpose, EmbeddingRequest, LlmError, LlmErrorCode
from app.infrastructure.llm.base import MAX_EMBEDDING_DIMENSIONS, check_vectors
from app.infrastructure.llm.factory import create_embedding_client
from app.infrastructure.llm.fake import FakeEmbeddingClient, fake_embedding
from app.infrastructure.llm.ollama import OllamaEmbeddingClient
from tests.conftest import NetworkDisabledError, make_settings

pytestmark = pytest.mark.anyio

OLLAMA_URL = "http://ollama.test:11434"
MODEL = "embed-test:0.6b"
# Stands in for confidential document text: must never appear in logs or errors.
CONFIDENTIAL = "Salary table for J. Doe, account 4711"


def request(*texts: str) -> EmbeddingRequest:
    return EmbeddingRequest(operation="test.embed", texts=texts, request_id="req-1")


def cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


# --- fake ------------------------------------------------------------------------


def test_fake_embedding_is_deterministic_unit_length_and_word_based() -> None:
    vpn = fake_embedding("How to reset the VPN token")
    assert vpn == fake_embedding("How to reset the VPN token")
    assert math.isclose(math.sqrt(sum(v * v for v in vpn)), 1.0)
    related = fake_embedding("Reset your VPN token in the portal")
    unrelated = fake_embedding("Printer toner replacement")
    assert cosine(vpn, related) > cosine(vpn, unrelated)


def test_fake_embedding_of_text_without_words_is_still_valid() -> None:
    assert check_vectors([list(fake_embedding("  -- !! "))], 1)


async def test_fake_client_returns_one_vector_per_text() -> None:
    client = FakeEmbeddingClient()
    result = await client.embed(request("a", "b c"))

    assert len(result.vectors) == 2
    assert result.dimensions == 64
    assert (result.provider, result.model) == ("fake", "fake-embedding")
    assert client.requests == [request("a", "b c")]


async def test_fake_client_can_fail() -> None:
    client = FakeEmbeddingClient(fail_with=LlmError(LlmErrorCode.UNAVAILABLE))
    with pytest.raises(LlmError) as error:
        await client.embed(request("a"))
    assert error.value.code is LlmErrorCode.UNAVAILABLE


# --- validation ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "vectors",
    [
        None,
        {"a": [1.0]},
        [[1.0]],  # one vector for two texts
        [[1.0], [1.0, 2.0]],  # mixed dimensions
        [[], []],
        [[1.0], ["x"]],
        [[1.0], [True]],
        [[1.0], [float("nan")]],
        [[1.0], [float("inf")]],
        [[1.0], [0.0]],  # zero vector
        [[1.0] * (MAX_EMBEDDING_DIMENSIONS + 1)] * 2,
    ],
)
def test_invalid_vectors_are_rejected(vectors: Any) -> None:
    with pytest.raises(LlmError) as error:
        check_vectors(vectors, 2)
    assert error.value.code is LlmErrorCode.INVALID_OUTPUT


def test_valid_vectors_become_float_tuples() -> None:
    assert check_vectors([[1, 0.5], [0, -2]], 2) == ((1.0, 0.5), (0.0, -2.0))


# --- Ollama adapter ---------------------------------------------------------------


class FakeOllamaEmbed:
    """Answers POST /api/embed from a queue of responses; records request bodies.
    A response may be a function of the request body."""

    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.bodies: list[dict[str, Any]] = []

    def handler(self, http_request: httpx.Request) -> httpx.Response:
        assert http_request.method == "POST"
        assert str(http_request.url) == f"{OLLAMA_URL}/api/embed"
        body = json.loads(http_request.content)
        self.bodies.append(body)
        response = self.responses.pop(0)
        if callable(response):
            response = response(body)
        if isinstance(response, Exception):
            raise response
        assert isinstance(response, httpx.Response)
        return response


def embed_response(body: dict[str, Any]) -> httpx.Response:
    """One 3-dimensional vector per input, derived from its position."""
    vectors = [[1.0, float(i), 0.5] for i, _ in enumerate(body["input"])]
    return httpx.Response(200, json={"model": MODEL, "embeddings": vectors, "prompt_eval_count": 7})


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def ollama(
    server: FakeOllamaEmbed,
    *,
    max_retries: int = 2,
    batch_size: int = 16,
    query_instruction: str | None = None,
) -> tuple[OllamaEmbeddingClient, Sleeps]:
    sleeps = Sleeps()
    client = OllamaEmbeddingClient(
        base_url=OLLAMA_URL,
        model=MODEL,
        timeout_seconds=30,
        max_retries=max_retries,
        batch_size=batch_size,
        query_instruction=query_instruction,
        transport=httpx.MockTransport(server.handler),
        sleep=sleeps,
    )
    return client, sleeps


async def test_ollama_embeds_in_batches_without_truncation() -> None:
    server = FakeOllamaEmbed(embed_response, embed_response, embed_response)
    client, _ = ollama(server, batch_size=2)

    result = await client.embed(request("a", "b", "c", "d", "e"))

    assert [body["input"] for body in server.bodies] == [["a", "b"], ["c", "d"], ["e"]]
    assert all(body["model"] == MODEL and body["truncate"] is False for body in server.bodies)
    assert len(result.vectors) == 5
    assert result.dimensions == 3
    assert result.input_tokens == 21
    assert (result.provider, result.model) == ("ollama", MODEL)
    await client.aclose()


async def test_ollama_adds_the_instruction_to_queries_only() -> None:
    server = FakeOllamaEmbed(embed_response, embed_response, embed_response)
    client, _ = ollama(server, query_instruction="Find passages that answer it")
    plain, _ = ollama(FakeOllamaEmbed(embed_response))

    await client.embed(request("reset vpn"))
    await client.embed(
        EmbeddingRequest(operation="q", texts=("reset vpn",), purpose=EmbeddingPurpose.QUERY)
    )

    assert server.bodies[0]["input"] == ["reset vpn"]
    assert server.bodies[1]["input"] == ["Instruct: Find passages that answer it\nQuery: reset vpn"]
    await client.aclose()
    await plain.aclose()


async def test_ollama_without_instruction_embeds_queries_as_they_are() -> None:
    server = FakeOllamaEmbed(embed_response)
    client, _ = ollama(server)

    await client.embed(
        EmbeddingRequest(operation="q", texts=("reset vpn",), purpose=EmbeddingPurpose.QUERY)
    )

    assert server.bodies[0]["input"] == ["reset vpn"]
    await client.aclose()


async def test_ollama_retries_transient_failures() -> None:
    server = FakeOllamaEmbed(httpx.Response(503), httpx.ConnectError("refused"), embed_response)
    client, sleeps = ollama(server)

    result = await client.embed(request("a"))

    assert len(result.vectors) == 1
    assert len(sleeps.delays) == 2
    await client.aclose()


async def test_ollama_gives_up_after_max_retries() -> None:
    server = FakeOllamaEmbed(httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow"))
    client, _ = ollama(server, max_retries=1)

    with pytest.raises(LlmError) as error:
        await client.embed(request("a"))
    assert error.value.code is LlmErrorCode.TIMEOUT
    await client.aclose()


async def test_ollama_missing_model_is_not_retried() -> None:
    server = FakeOllamaEmbed(httpx.Response(404, json={"error": "model not found"}))
    client, sleeps = ollama(server)

    with pytest.raises(LlmError) as error:
        await client.embed(request("a"))
    assert error.value.code is LlmErrorCode.NOT_CONFIGURED
    assert sleeps.delays == []
    await client.aclose()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"embeddings": [[1.0, 2.0]]}),  # one vector for two texts
        httpx.Response(200, json={"embeddings": [[1.0], [0.0]]}),
        httpx.Response(200, json={"nothing": True}),
        httpx.Response(200, text="not json"),
    ],
)
async def test_ollama_rejects_invalid_output(response: httpx.Response) -> None:
    client, sleeps = ollama(FakeOllamaEmbed(response))

    with pytest.raises(LlmError) as error:
        await client.embed(request("a", "b"))
    assert error.value.code is LlmErrorCode.INVALID_OUTPUT
    assert sleeps.delays == []
    await client.aclose()


async def test_ollama_rejects_batches_of_different_dimensions() -> None:
    def other_dimension(body: dict[str, Any]) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[1.0, 2.0]] * len(body["input"])})

    server = FakeOllamaEmbed(embed_response, other_dimension)
    client, _ = ollama(server, batch_size=1)

    with pytest.raises(LlmError) as error:
        await client.embed(request("a", "b"))
    assert error.value.code is LlmErrorCode.INVALID_OUTPUT
    await client.aclose()


async def test_ollama_logs_metadata_but_never_content(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.llm")
    client, _ = ollama(FakeOllamaEmbed(embed_response, httpx.Response(500)), max_retries=0)

    await client.embed(request(CONFIDENTIAL))
    with pytest.raises(LlmError):
        await client.embed(request(CONFIDENTIAL))

    records = [r for r in caplog.records if r.getMessage() == "embedding call completed"]
    assert [getattr(r, "outcome", None) for r in records] == ["ok", "error"]
    ok = records[0]
    assert getattr(ok, "inputCount", None) == 1
    assert getattr(ok, "inputChars", None) == len(CONFIDENTIAL)
    assert getattr(ok, "dimensions", None) == 3
    assert getattr(records[1], "errorCode", None) == "LLM_UNAVAILABLE"
    assert CONFIDENTIAL not in caplog.text
    await client.aclose()


async def test_real_network_is_blocked() -> None:
    client = OllamaEmbeddingClient(
        base_url=OLLAMA_URL, model=MODEL, timeout_seconds=1, max_retries=0
    )
    with pytest.raises(NetworkDisabledError):
        await client.embed(request("a"))
    await client.aclose()


# --- factory and settings ---------------------------------------------------------


async def test_factory_defaults_to_fake_embeddings() -> None:
    client = create_embedding_client(make_settings())
    assert (client.provider, client.model) == ("fake", "fake-embedding")
    await client.aclose()


async def test_factory_builds_ollama_embeddings() -> None:
    client = create_embedding_client(
        make_settings(ai_provider="ollama", ai_model="qwen:4b", ai_embedding_model=MODEL)
    )
    assert isinstance(client, OllamaEmbeddingClient)
    assert client.model == MODEL
    await client.aclose()


async def test_ollama_without_embedding_model_fails_safely() -> None:
    settings = make_settings(ai_provider="ollama", ai_model="qwen:4b", ai_embedding_model="  ")
    assert settings.ai_embedding_model is None
    client = create_embedding_client(settings)

    with pytest.raises(LlmError) as error:
        await client.embed(request("a"))
    assert error.value.code is LlmErrorCode.NOT_CONFIGURED
    await client.aclose()


def test_retrieval_settings() -> None:
    defaults = make_settings()
    assert defaults.ai_retrieval_min_score == 0.6
    assert defaults.ai_embedding_query_instruction is None
    assert make_settings(ai_embedding_query_instruction="  ").ai_embedding_query_instruction is None
    for bad in (1.5, -1.5):
        with pytest.raises(ConfigError, match="AI_RETRIEVAL_MIN_SCORE"):
            make_settings(ai_retrieval_min_score=bad)


# --- pgvector text format --------------------------------------------------------


def test_vector_text_round_trip() -> None:
    values = (0.1, -2.5, 3.0, 1e-7)
    text = to_pgvector_text(values)
    assert text == "[0.1,-2.5,3.0,1e-07]"
    assert from_pgvector_text(text) == values
    assert from_pgvector_text(" [1, 2.5] ") == (1.0, 2.5)


@pytest.mark.parametrize("values", [(), (float("nan"),), (1.0, float("inf"))])
def test_vector_text_rejects_invalid_values(values: tuple[float, ...]) -> None:
    with pytest.raises(ValueError):
        to_pgvector_text(values)


def test_vector_text_rejects_other_formats() -> None:
    with pytest.raises(ValueError):
        from_pgvector_text("{1,2}")
