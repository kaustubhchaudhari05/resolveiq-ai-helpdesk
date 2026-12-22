"""Access-token validation.

Keycloak proves who the caller is. Organization membership and permissions are
checked by the application, never inferred from the token alone.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import jwt

ALGORITHM = "RS256"
SUPER_ADMIN_ROLE = "SUPER_ADMIN"
# Keycloak access tokens are a few KB; anything far larger is not ours.
MAX_TOKEN_LENGTH = 8192
REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "sub"]


class UnknownKeyError(Exception):
    """The token names a signing key the identity provider does not publish."""


class KeySourceUnavailableError(Exception):
    """The signing keys could not be loaded (identity provider unreachable)."""


class InvalidTokenError(Exception):
    """The token must be rejected. `reason` is safe to log; the token is not."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AuthUnavailableError(Exception):
    """Tokens cannot be checked right now; the request should fail with 503."""


class KeySource(Protocol):
    async def get_signing_key(self, kid: str) -> jwt.PyJWK: ...


@dataclass(frozen=True)
class Principal:
    """The authenticated caller, as stated by a validated access token."""

    subject: str
    username: str | None
    email: str | None
    realm_roles: frozenset[str]
    # From `exp`; used to end long-lived connections (WebSockets) on time.
    expires_at: datetime | None = None

    @property
    def is_super_admin(self) -> bool:
        return SUPER_ADMIN_ROLE in self.realm_roles


# Most specific first: several of these subclass each other.
_REJECTION_REASONS: list[tuple[type[jwt.InvalidTokenError], str]] = [
    (jwt.ExpiredSignatureError, "expired"),
    (jwt.ImmatureSignatureError, "not_yet_valid"),
    (jwt.InvalidAudienceError, "wrong_audience"),
    (jwt.InvalidIssuerError, "wrong_issuer"),
    (jwt.MissingRequiredClaimError, "missing_claim"),
    (jwt.InvalidSignatureError, "bad_signature"),
    (jwt.InvalidAlgorithmError, "unsupported_algorithm"),
    (jwt.DecodeError, "malformed"),
]


def _rejection_reason(error: jwt.InvalidTokenError) -> str:
    for error_type, reason in _REJECTION_REASONS:
        if isinstance(error, error_type):
            return reason
    return "invalid"


def _optional_str(claims: dict[str, Any], name: str) -> str | None:
    value = claims.get(name)
    return value if isinstance(value, str) and value else None


def _realm_roles(claims: dict[str, Any]) -> frozenset[str]:
    realm_access = claims.get("realm_access")
    roles = realm_access.get("roles") if isinstance(realm_access, dict) else None
    if not isinstance(roles, list):
        return frozenset()
    return frozenset(role for role in roles if isinstance(role, str))


class TokenValidator:
    def __init__(
        self,
        keys: KeySource,
        *,
        issuer: str,
        audience: str,
        leeway_seconds: float = 30,
    ) -> None:
        self._keys = keys
        self._issuer = issuer
        self._audience = audience
        self._leeway_seconds = leeway_seconds

    async def validate(self, token: str) -> Principal:
        """Return the caller of a valid access token, or raise InvalidTokenError.

        Raises AuthUnavailableError when the signing keys cannot be loaded.
        """
        if len(token) > MAX_TOKEN_LENGTH:
            raise InvalidTokenError("too_large")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError:
            raise InvalidTokenError("malformed") from None
        # Checked before looking up a key: never let the token choose the algorithm.
        if header.get("alg") != ALGORITHM:
            raise InvalidTokenError("unsupported_algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise InvalidTokenError("missing_key_id")

        try:
            key = await self._keys.get_signing_key(kid)
        except UnknownKeyError:
            raise InvalidTokenError("unknown_key") from None
        except KeySourceUnavailableError:
            raise AuthUnavailableError from None

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key.key,
                algorithms=[ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway_seconds,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.InvalidTokenError as error:
            raise InvalidTokenError(_rejection_reason(error)) from None

        # Keycloak marks access tokens "Bearer"; ID and refresh tokens are not accepted.
        if claims.get("typ") != "Bearer":
            raise InvalidTokenError("not_an_access_token")
        subject = _optional_str(claims, "sub")
        if subject is None:
            raise InvalidTokenError("missing_claim")

        return Principal(
            subject=subject,
            username=_optional_str(claims, "preferred_username"),
            email=_optional_str(claims, "email"),
            realm_roles=_realm_roles(claims),
            expires_at=_expiry(claims),
        )


def _expiry(claims: dict[str, Any]) -> datetime | None:
    value = claims.get("exp")
    if isinstance(value, int | float) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, UTC)
    return None
