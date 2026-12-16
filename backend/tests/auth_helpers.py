"""Locally generated signing keys and tokens. Tests never contact Keycloak."""

import json
import time
from functools import cache
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.security import (
    KeySourceUnavailableError,
    TokenValidator,
    UnknownKeyError,
)

TEST_ISSUER = "https://keycloak.test/realms/resolveiq"
TEST_AUDIENCE = "resolveiq-api"
TEST_KID = "test-key-1"


@cache
def private_key(name: str = "default") -> rsa.RSAPrivateKey:
    """One RSA key per name, generated once per test run."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_jwk(name: str = "default", kid: str = TEST_KID, **extra: Any) -> dict[str, Any]:
    jwk: dict[str, Any] = json.loads(
        jwt.algorithms.RSAAlgorithm.to_jwk(private_key(name).public_key())
    )
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"}, **extra)
    return jwk


def claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    values: dict[str, Any] = {
        "iss": TEST_ISSUER,
        "aud": [TEST_AUDIENCE, "account"],
        "sub": "3fbd1a0d-2022-4dd8-928f-a6aa427d6f3a",
        "typ": "Bearer",
        "azp": "resolveiq-web",
        "iat": now,
        "exp": now + 300,
        "preferred_username": "alice.admin",
        "email": "alice.admin@example.test",
        "realm_access": {"roles": ["default-roles-resolveiq", "offline_access"]},
    }
    values.update(overrides)
    return {name: value for name, value in values.items() if value is not None}


def make_token(
    *,
    key_name: str = "default",
    kid: str | None = TEST_KID,
    headers: dict[str, Any] | None = None,
    **claim_overrides: Any,
) -> str:
    """An RS256 access token. Pass a claim as None to leave it out."""
    all_headers = dict(headers or {})
    if kid is not None:
        all_headers["kid"] = kid
    return jwt.encode(
        claims(**claim_overrides), private_key(key_name), algorithm="RS256", headers=all_headers
    )


class StaticKeySource:
    """Serves fixed keys; `unavailable=True` simulates an unreachable Keycloak."""

    def __init__(self, *jwks: dict[str, Any], unavailable: bool = False) -> None:
        self.keys = {jwk["kid"]: jwt.PyJWK(jwk) for jwk in (jwks or (public_jwk(),))}
        self.unavailable = unavailable

    async def get_signing_key(self, kid: str) -> jwt.PyJWK:
        if self.unavailable:
            raise KeySourceUnavailableError
        try:
            return self.keys[kid]
        except KeyError:
            raise UnknownKeyError from None


def make_validator(keys: StaticKeySource | None = None) -> TokenValidator:
    return TokenValidator(keys or StaticKeySource(), issuer=TEST_ISSUER, audience=TEST_AUDIENCE)
