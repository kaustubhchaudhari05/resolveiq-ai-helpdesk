"""TokenValidator: signature, issuer, audience, expiry and token-type checks."""

import base64
import hashlib
import hmac
import json
import time
from typing import Any, cast

import jwt
import pytest
from cryptography.hazmat.primitives import serialization

from app.core.security import (
    MAX_TOKEN_LENGTH,
    AuthUnavailableError,
    InvalidTokenError,
)
from tests.auth_helpers import (
    TEST_KID,
    StaticKeySource,
    make_token,
    make_validator,
    private_key,
    public_jwk,
)

pytestmark = pytest.mark.anyio


async def assert_rejected(token: str, reason: str, keys: StaticKeySource | None = None) -> None:
    with pytest.raises(InvalidTokenError) as exc_info:
        await make_validator(keys).validate(token)
    assert exc_info.value.reason == reason


def b64(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


async def test_valid_token_gives_principal() -> None:
    principal = await make_validator().validate(make_token())

    assert principal.subject == "3fbd1a0d-2022-4dd8-928f-a6aa427d6f3a"
    assert principal.username == "alice.admin"
    assert principal.email == "alice.admin@example.test"
    assert principal.realm_roles == {"default-roles-resolveiq", "offline_access"}
    assert not principal.is_super_admin


async def test_principal_carries_the_expiry() -> None:
    expires = int(time.time()) + 120

    principal = await make_validator().validate(make_token(exp=expires))

    assert principal.expires_at is not None
    assert principal.expires_at.timestamp() == expires
    assert principal.expires_at.tzinfo is not None


async def test_super_admin_role_comes_from_realm_roles() -> None:
    token = make_token(realm_access={"roles": ["SUPER_ADMIN"]})

    assert (await make_validator().validate(token)).is_super_admin


async def test_optional_claims_may_be_missing() -> None:
    token = make_token(preferred_username=None, email=None, realm_access=None)

    principal = await make_validator().validate(token)

    assert principal.username is None
    assert principal.email is None
    assert principal.realm_roles == frozenset()


async def test_audience_may_be_a_single_string() -> None:
    principal = await make_validator().validate(make_token(aud="resolveiq-api"))
    assert principal.subject


async def test_expired_token_is_rejected() -> None:
    now = int(time.time())
    await assert_rejected(make_token(iat=now - 400, exp=now - 60), "expired")


async def test_small_clock_skew_is_tolerated() -> None:
    now = int(time.time())
    token = make_token(iat=now - 300, exp=now - 10)

    assert (await make_validator().validate(token)).subject


async def test_token_issued_in_the_future_is_rejected() -> None:
    now = int(time.time())
    await assert_rejected(make_token(iat=now + 600, exp=now + 900), "not_yet_valid")


async def test_wrong_issuer_is_rejected() -> None:
    await assert_rejected(make_token(iss="https://evil.test/realms/resolveiq"), "wrong_issuer")


async def test_wrong_audience_is_rejected() -> None:
    await assert_rejected(make_token(aud=["account"]), "wrong_audience")


@pytest.mark.parametrize("claim", ["exp", "iat", "iss", "aud", "sub"])
async def test_required_claims(claim: str) -> None:
    await assert_rejected(make_token(**cast(dict[str, Any], {claim: None})), "missing_claim")


async def test_empty_subject_is_rejected() -> None:
    await assert_rejected(make_token(sub=""), "missing_claim")


async def test_signature_from_another_key_is_rejected() -> None:
    # Same key id as the published key, signed with a different private key.
    await assert_rejected(make_token(key_name="attacker"), "bad_signature")


async def test_tampered_payload_is_rejected() -> None:
    header, _, signature = make_token().split(".")
    forged = b64({**jwt.decode(make_token(), options={"verify_signature": False}), "sub": "x"})

    await assert_rejected(f"{header}.{forged}.{signature}", "bad_signature")


async def test_unknown_key_id_is_rejected() -> None:
    await assert_rejected(make_token(kid="rotated-away"), "unknown_key")


async def test_missing_key_id_is_rejected() -> None:
    await assert_rejected(make_token(kid=None), "missing_key_id")


async def test_unsigned_token_is_rejected() -> None:
    token = jwt.encode({"sub": "x"}, "", algorithm="none", headers={"kid": TEST_KID})
    await assert_rejected(token, "unsupported_algorithm")


async def test_hmac_signed_with_public_key_is_rejected() -> None:
    # Classic algorithm confusion: HS256 using the published public key as the secret.
    public_pem = (
        private_key()
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    header = b64({"alg": "HS256", "typ": "JWT", "kid": TEST_KID})
    payload = b64(jwt.decode(make_token(), options={"verify_signature": False}))

    signature = (
        base64.urlsafe_b64encode(
            hmac.new(public_pem, f"{header}.{payload}".encode(), hashlib.sha256).digest()
        )
        .rstrip(b"=")
        .decode()
    )

    await assert_rejected(f"{header}.{payload}.{signature}", "unsupported_algorithm")


async def test_id_token_is_rejected() -> None:
    await assert_rejected(make_token(typ="ID"), "not_an_access_token")


async def test_refresh_token_is_rejected() -> None:
    await assert_rejected(make_token(typ="Refresh"), "not_an_access_token")


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b.c", "....."])
async def test_malformed_token_is_rejected(token: str) -> None:
    await assert_rejected(token, "malformed")


async def test_oversized_token_is_rejected() -> None:
    await assert_rejected("a" * (MAX_TOKEN_LENGTH + 1), "too_large")


async def test_rotated_keys_are_all_accepted() -> None:
    keys = StaticKeySource(public_jwk(), public_jwk("next", kid="test-key-2"))

    principal = await make_validator(keys).validate(make_token(key_name="next", kid="test-key-2"))

    assert principal.subject


async def test_unreachable_key_source_is_not_a_token_error() -> None:
    with pytest.raises(AuthUnavailableError):
        await make_validator(StaticKeySource(unavailable=True)).validate(make_token())
