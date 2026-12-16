"""JwksClient: caching, key rotation, rate limiting and failures (no network)."""

import asyncio
from typing import Any

import httpx
import pytest

from app.core.security import KeySourceUnavailableError, UnknownKeyError
from app.infrastructure.keycloak import JwksClient
from tests.auth_helpers import TEST_KID, public_jwk

pytestmark = pytest.mark.anyio

JWKS_URL = "https://keycloak.test/realms/resolveiq/protocol/openid-connect/certs"


class FakeKeycloak:
    """Serves a JWK set through httpx.MockTransport and counts requests."""

    def __init__(self, *jwks: dict[str, Any]) -> None:
        self.document: Any = {"keys": list(jwks or (public_jwk(),))}
        self.status = 200
        self.requests = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        assert str(request.url) == JWKS_URL
        if self.status != 200:
            return httpx.Response(self.status, text="secret internal detail")
        if isinstance(self.document, str):
            return httpx.Response(200, text=self.document)
        return httpx.Response(200, json=self.document)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_client(keycloak: FakeKeycloak, clock: FakeClock) -> JwksClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(keycloak.handler))
    return JwksClient(
        JWKS_URL,
        http_client=http,
        max_age_seconds=3600,
        min_refresh_interval_seconds=30,
        clock=clock,
    )


async def test_keys_are_fetched_once_and_cached() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    client = make_client(keycloak, clock)

    first = await client.get_signing_key(TEST_KID)
    second = await client.get_signing_key(TEST_KID)

    assert first.key_id == TEST_KID
    assert second is first
    assert keycloak.requests == 1


async def test_concurrent_requests_fetch_once() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    client = make_client(keycloak, clock)

    await asyncio.gather(*(client.get_signing_key(TEST_KID) for _ in range(10)))

    assert keycloak.requests == 1


async def test_keys_are_refreshed_after_max_age() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    client = make_client(keycloak, clock)
    await client.get_signing_key(TEST_KID)

    clock.now += 3600
    await client.get_signing_key(TEST_KID)

    assert keycloak.requests == 2


async def test_unknown_key_triggers_refresh_for_rotation() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    client = make_client(keycloak, clock)
    await client.get_signing_key(TEST_KID)

    keycloak.document = {"keys": [public_jwk(), public_jwk("next", kid="test-key-2")]}
    clock.now += 31
    key = await client.get_signing_key("test-key-2")

    assert key.key_id == "test-key-2"
    assert keycloak.requests == 2


async def test_unknown_keys_cannot_flood_keycloak() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    client = make_client(keycloak, clock)
    await client.get_signing_key(TEST_KID)

    for _ in range(20):
        with pytest.raises(UnknownKeyError):
            await client.get_signing_key("made-up")
        clock.now += 1

    assert keycloak.requests == 1


async def test_unreachable_keycloak_without_cached_keys() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    keycloak.status = 503
    client = make_client(keycloak, clock)

    with pytest.raises(KeySourceUnavailableError):
        await client.get_signing_key(TEST_KID)
    # A second request right away fails fast instead of calling Keycloak again.
    with pytest.raises(KeySourceUnavailableError):
        await client.get_signing_key(TEST_KID)
    assert keycloak.requests == 1

    keycloak.status = 200
    clock.now += 30
    assert (await client.get_signing_key(TEST_KID)).key_id == TEST_KID


async def test_failed_refresh_keeps_cached_keys() -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    client = make_client(keycloak, clock)
    await client.get_signing_key(TEST_KID)

    keycloak.status = 500
    clock.now += 3600

    assert (await client.get_signing_key(TEST_KID)).key_id == TEST_KID
    assert keycloak.requests == 2


async def test_failure_is_logged_without_response_body(caplog: pytest.LogCaptureFixture) -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    keycloak.status = 500
    client = make_client(keycloak, clock)

    with pytest.raises(KeySourceUnavailableError):
        await client.get_signing_key(TEST_KID)

    assert "jwks refresh failed" in caplog.text
    assert "secret internal detail" not in caplog.text


@pytest.mark.parametrize("document", ["not json", {"no": "keys"}, ["a", "list"]])
async def test_invalid_jwks_document(document: Any) -> None:
    keycloak, clock = FakeKeycloak(), FakeClock()
    keycloak.document = document
    client = make_client(keycloak, clock)

    with pytest.raises(KeySourceUnavailableError):
        await client.get_signing_key(TEST_KID)


async def test_only_rsa_signing_keys_are_used() -> None:
    clock = FakeClock()
    keycloak = FakeKeycloak(
        public_jwk(kid="enc-key", use="enc"),
        public_jwk(kid="other-alg", alg="RS512"),
        {"kid": "ec-key", "kty": "EC", "crv": "P-256", "x": "a", "y": "b"},
        {"kid": "broken", "kty": "RSA", "n": "!!", "e": "AQAB"},
        {"kty": "RSA", "n": "x", "e": "AQAB"},
        public_jwk(),
    )
    client = make_client(keycloak, clock)

    assert (await client.get_signing_key(TEST_KID)).key_id == TEST_KID
    for kid in ("enc-key", "other-alg", "ec-key", "broken"):
        with pytest.raises(UnknownKeyError):
            await client.get_signing_key(kid)


async def test_owned_http_client_is_closed() -> None:
    client = JwksClient(JWKS_URL)
    await client.aclose()
    assert client._http.is_closed
