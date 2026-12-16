"""Downloads and caches the identity provider's public signing keys (JWKS)."""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt

from app.core.security import ALGORITHM, KeySourceUnavailableError, UnknownKeyError

logger = logging.getLogger("app.auth")


def _parse_keys(document: Any) -> dict[str, jwt.PyJWK]:
    """Usable RSA signing keys by key id. Other and malformed keys are skipped."""
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError("not a JWK set")
    keys: dict[str, jwt.PyJWK] = {}
    for jwk in document["keys"]:
        if not isinstance(jwk, dict) or not isinstance(jwk.get("kid"), str):
            continue
        # Keycloak also publishes an encryption key ("use": "enc"); only signing keys count.
        if jwk.get("kty") != "RSA" or jwk.get("use", "sig") != "sig":
            continue
        if jwk.get("alg", ALGORITHM) != ALGORITHM:
            continue
        try:
            keys[jwk["kid"]] = jwt.PyJWK(jwk, algorithm=ALGORITHM)
        except (jwt.PyJWTError, ValueError, TypeError):
            continue
    return keys


class JwksClient:
    """Keys are cached and refreshed after `max_age_seconds`, or sooner when a
    token names an unknown key (key rotation). Downloads are rate-limited by
    `min_refresh_interval_seconds` so bad tokens cannot flood the identity provider."""

    def __init__(
        self,
        url: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 5.0,
        max_age_seconds: float = 3600,
        min_refresh_interval_seconds: float = 30,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._owns_http_client = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._max_age = max_age_seconds
        self._min_interval = min_refresh_interval_seconds
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._last_attempt: float | None = None
        self._lock = asyncio.Lock()

    async def get_signing_key(self, kid: str) -> jwt.PyJWK:
        if self._is_stale(self._clock()):
            await self._refresh(force=False)
        key = self._keys.get(kid)
        if key is None:
            await self._refresh(force=True)
            key = self._keys.get(kid)
        if key is None:
            raise UnknownKeyError
        return key

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    def _is_stale(self, now: float) -> bool:
        return self._fetched_at is None or now - self._fetched_at >= self._max_age

    async def _refresh(self, *, force: bool) -> None:
        async with self._lock:
            now = self._clock()
            # Another request may have refreshed while this one waited for the lock.
            if not force and not self._is_stale(now):
                return
            if self._last_attempt is not None and now - self._last_attempt < self._min_interval:
                if self._keys:
                    return
                raise KeySourceUnavailableError
            self._last_attempt = now
            try:
                response = await self._http.get(self._url)
                response.raise_for_status()
                keys = _parse_keys(response.json())
            except (httpx.HTTPError, ValueError) as error:
                # The URL and response body are not logged: only what failed.
                logger.warning("jwks refresh failed", extra={"errorType": type(error).__name__})
                if self._keys:
                    return  # keep serving the keys we have
                raise KeySourceUnavailableError from None
            self._keys = keys
            self._fetched_at = now
            logger.info("jwks refreshed", extra={"keyCount": len(keys)})
