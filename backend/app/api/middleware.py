"""Request context: request ID, request logging, and the last-resort 500 handler.

Written as plain ASGI middleware (not BaseHTTPMiddleware) and placed outermost, so
every response, including unexpected-error 500s and CORS preflights, gets an
X-Request-Id header and one log line.
"""

import logging
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response

logger = logging.getLogger("app.request")

REQUEST_ID_HEADER = "X-Request-Id"


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Always generated server-side; a client-supplied ID is not trusted.
        request_id = str(uuid.uuid4())
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            logger.exception(
                "unhandled error", extra={"requestId": request_id, "path": scope["path"]}
            )
            if response_started:
                raise
            response = error_response(
                Request(scope),
                500,
                "INTERNAL_ERROR",
                "An unexpected error occurred. Please try again.",
            )
            await response(scope, receive, send_with_request_id)
        finally:
            fields = {
                "requestId": request_id,
                "method": scope["method"],
                "path": scope["path"],  # no query string: it may carry sensitive values
                "status": status_code,
                "durationMs": round((time.perf_counter() - started) * 1000, 1),
            }
            if "error_code" in state:
                fields["errorCode"] = state["error_code"]
            logger.info("request completed", extra=fields)
