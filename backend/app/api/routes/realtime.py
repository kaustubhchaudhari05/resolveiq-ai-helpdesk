"""GET /api/v1/ws: realtime events for one organization.

Protocol (JSON text messages):
- client → `{"type": "auth", "token": "<access token>", "organizationId": "<uuid>"}`
  as the first message, within AUTH_TIMEOUT_SECONDS. The token and membership are
  checked like a REST request. Server → `{"type": "ready"}`.
- client → the same auth message again after every token refresh (same user
  and organization); the role is re-read.
- server → `{"type": "ping"}` every PING_INTERVAL_SECONDS; client → `{"type": "pong"}`.
- server → events `{"type": "ticket.changed", ...}` (ids only; reload over REST).

The connection is closed when the token expires without a new one (4401), when
the user stops being a member (4403), without auth in time (4408), on a bad
message (1008) and when the user has too many connections (1013).
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.core.config import Settings
from app.core.permissions import OrgRole, Permission, role_has_permission
from app.core.security import (
    MAX_TOKEN_LENGTH,
    AuthUnavailableError,
    InvalidTokenError,
    Principal,
    TokenValidator,
)
from app.infrastructure.database import Database
from app.modules.organizations.repository import MembershipRepository
from app.modules.realtime.hub import Connection, ConnectionHub, Signal
from app.modules.users.service import sync_user

router = APIRouter(tags=["realtime"])
logger = logging.getLogger("app.realtime")

AUTH_TIMEOUT_SECONDS = 5.0
PING_INTERVAL_SECONDS = 25.0
MAX_MESSAGE_BYTES = 16 * 1024

CLOSE_BAD_MESSAGE = 1008
CLOSE_TRY_AGAIN_LATER = 1013
CLOSE_SERVER_ERROR = 1011
CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_AUTH_TIMEOUT = 4408


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class AuthMessage(_Message):
    type: Literal["auth"]
    token: Annotated[str, Field(min_length=1, max_length=MAX_TOKEN_LENGTH)]
    organization_id: Annotated[uuid.UUID, Field(alias="organizationId")]


class PongMessage(_Message):
    type: Literal["pong"]


ClientMessage = Annotated[AuthMessage | PongMessage, Field(discriminator="type")]
_client_message: TypeAdapter[AuthMessage | PongMessage] = TypeAdapter(ClientMessage)


class CloseConnection(Exception):
    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass
class _Session:
    subject: str
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: OrgRole
    # time.monotonic() deadline from the token's `exp` (None: no expiry claim).
    expires_at: float | None


def _is_staff(role: OrgRole) -> bool:
    return role_has_permission(role, Permission.TICKET_READ_ALL)


def _deadline(principal: Principal) -> float | None:
    if principal.expires_at is None:
        return None
    remaining = (principal.expires_at - datetime.now(UTC)).total_seconds()
    return time.monotonic() + max(0.0, remaining)


async def _receive_message(websocket: WebSocket) -> AuthMessage | PongMessage:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    text = message.get("text")
    if text is None:
        raise CloseConnection(CLOSE_BAD_MESSAGE, "binary")
    if len(text.encode()) > MAX_MESSAGE_BYTES:
        raise CloseConnection(CLOSE_BAD_MESSAGE, "too_large")
    try:
        return _client_message.validate_json(text)
    except ValidationError:
        raise CloseConnection(CLOSE_BAD_MESSAGE, "invalid_message") from None


async def _authenticate(websocket: WebSocket, message: AuthMessage) -> _Session:
    validator = cast(TokenValidator, websocket.app.state.token_validator)
    database = cast(Database, websocket.app.state.database)
    try:
        principal = await validator.validate(message.token)
    except InvalidTokenError as error:
        raise CloseConnection(CLOSE_UNAUTHORIZED, error.reason) from None
    except AuthUnavailableError:
        raise CloseConnection(CLOSE_TRY_AGAIN_LATER, "auth_unavailable") from None
    async with database.session() as session:
        user = await sync_user(session, principal)
        membership = await MembershipRepository(session).get_for_user(
            message.organization_id, user.id
        )
    if membership is None:
        raise CloseConnection(CLOSE_FORBIDDEN, "not_a_member")
    return _Session(
        subject=principal.subject,
        user_id=user.id,
        organization_id=message.organization_id,
        role=membership.role,
        expires_at=_deadline(principal),
    )


async def _current_role(websocket: WebSocket, session: _Session) -> OrgRole | None:
    database = cast(Database, websocket.app.state.database)
    async with database.session() as db:
        membership = await MembershipRepository(db).get_for_user(
            session.organization_id, session.user_id
        )
    return None if membership is None else membership.role


def _origin_allowed(websocket: WebSocket) -> bool:
    """Browsers always send Origin; it must be one of the app's origins. Other
    clients (no Origin) still need a valid token."""
    origin = websocket.headers.get("origin")
    settings = cast(Settings, websocket.app.state.settings)
    return origin is None or origin in settings.cors_origins


@router.websocket("/ws")
async def realtime(websocket: WebSocket) -> None:
    if not _origin_allowed(websocket):
        logger.info("realtime refused", extra={"reason": "origin"})
        await websocket.close(code=CLOSE_BAD_MESSAGE)  # before accept: HTTP 403
        return
    await websocket.accept()
    hub = cast(ConnectionHub, websocket.app.state.hub)
    started = time.monotonic()
    connection: Connection | None = None
    session: _Session | None = None
    close_code = 1000
    reason = "normal"
    try:
        try:
            first = await asyncio.wait_for(_receive_message(websocket), AUTH_TIMEOUT_SECONDS)
        except TimeoutError:
            raise CloseConnection(CLOSE_AUTH_TIMEOUT, "auth_timeout") from None
        if not isinstance(first, AuthMessage):
            raise CloseConnection(CLOSE_UNAUTHORIZED, "auth_required")
        session = await _authenticate(websocket, first)
        connection = Connection(
            user_id=session.user_id,
            organization_id=session.organization_id,
            is_staff=_is_staff(session.role),
        )
        if not hub.register(connection):
            connection = None
            raise CloseConnection(CLOSE_TRY_AGAIN_LATER, "too_many_connections")
        await websocket.send_json({"type": "ready"})
        logger.info(
            "realtime connected",
            extra={"organizationId": str(session.organization_id), "userId": str(session.user_id)},
        )
        await _serve(websocket, session, connection)
    except CloseConnection as close:
        close_code, reason = close.code, close.reason
        await _close(websocket, close.code)
    except WebSocketDisconnect as disconnect:
        close_code, reason = disconnect.code, "client_closed"
    except Exception as error:
        close_code, reason = CLOSE_SERVER_ERROR, "error"
        logger.error("realtime connection failed", extra={"errorType": type(error).__name__})
        await _close(websocket, CLOSE_SERVER_ERROR)
    finally:
        if connection is not None:
            hub.unregister(connection)
        logger.info(
            "realtime closed",
            extra={
                "organizationId": None if session is None else str(session.organization_id),
                "userId": None if session is None else str(session.user_id),
                "closeCode": close_code,
                "reason": reason,
                "durationMs": round((time.monotonic() - started) * 1000),
            },
        )


async def _close(websocket: WebSocket, code: int) -> None:
    try:
        await websocket.close(code=code)
    except (RuntimeError, WebSocketDisconnect):
        pass  # already closed


async def _serve(websocket: WebSocket, session: _Session, connection: Connection) -> None:
    receive: asyncio.Task[AuthMessage | PongMessage] = asyncio.create_task(
        _receive_message(websocket)
    )
    queued: asyncio.Task[str | Signal] = asyncio.create_task(connection.queue.get())
    next_ping = time.monotonic() + PING_INTERVAL_SECONDS
    try:
        while True:
            deadlines = [next_ping]
            if session.expires_at is not None:
                deadlines.append(session.expires_at)
            timeout = max(0.0, min(deadlines) - time.monotonic())
            done, _ = await asyncio.wait(
                {receive, queued}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
            )
            now = time.monotonic()
            if session.expires_at is not None and now >= session.expires_at:
                raise CloseConnection(CLOSE_UNAUTHORIZED, "token_expired")
            if receive in done:
                await _handle(websocket, session, connection, receive.result())
                receive = asyncio.create_task(_receive_message(websocket))
            if queued in done:
                await _deliver(websocket, session, connection, queued.result())
                queued = asyncio.create_task(connection.queue.get())
            if now >= next_ping:
                await websocket.send_json({"type": "ping"})
                next_ping = now + PING_INTERVAL_SECONDS
    finally:
        receive.cancel()
        queued.cancel()


async def _handle(
    websocket: WebSocket,
    session: _Session,
    connection: Connection,
    message: AuthMessage | PongMessage,
) -> None:
    if isinstance(message, PongMessage):
        return
    # Re-authentication with a refreshed token: same user, same organization.
    if message.organization_id != session.organization_id:
        raise CloseConnection(CLOSE_BAD_MESSAGE, "organization_changed")
    renewed = await _authenticate(websocket, message)
    if renewed.subject != session.subject:
        raise CloseConnection(CLOSE_UNAUTHORIZED, "user_changed")
    session.expires_at = renewed.expires_at
    session.role = renewed.role
    connection.is_staff = _is_staff(renewed.role)


async def _deliver(
    websocket: WebSocket, session: _Session, connection: Connection, item: str | Signal
) -> None:
    if item is Signal.OVERLOADED:
        raise CloseConnection(CLOSE_TRY_AGAIN_LATER, "overloaded")
    if item is Signal.RECHECK_MEMBERSHIP:
        role = await _current_role(websocket, session)
        if role is None:
            raise CloseConnection(CLOSE_FORBIDDEN, "membership_removed")
        session.role = role
        connection.is_staff = _is_staff(role)
        return
    await websocket.send_text(item)
