"""Authentication dependency: the caller of a request, from its Bearer token."""

import logging
from typing import Annotated, cast

from fastapi import Depends, Request

from app.core.errors import AppError
from app.core.security import (
    AuthUnavailableError,
    InvalidTokenError,
    Principal,
    TokenValidator,
)

logger = logging.getLogger("app.auth")


def _unauthenticated() -> AppError:
    return AppError(
        401,
        "UNAUTHENTICATED",
        "Authentication is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_principal(request: Request) -> Principal:
    """Require a valid access token. 401 if missing or invalid, 503 if keys are unavailable."""
    header = request.headers.get("Authorization")
    if header is None:
        raise _unauthenticated()
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise _unauthenticated()

    validator = cast(TokenValidator, request.app.state.token_validator)
    try:
        principal = await validator.validate(token)
    except InvalidTokenError as error:
        # Log why, never the token.
        logger.info(
            "token rejected",
            extra={"requestId": getattr(request.state, "request_id", None), "reason": error.reason},
        )
        raise AppError(
            401,
            "INVALID_TOKEN",
            "The access token is invalid or expired.",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        ) from None
    except AuthUnavailableError:
        logger.warning(
            "token check unavailable",
            extra={"requestId": getattr(request.state, "request_id", None)},
        )
        raise AppError(
            503,
            "AUTH_UNAVAILABLE",
            "Sign-in cannot be checked right now. Please try again shortly.",
        ) from None
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
