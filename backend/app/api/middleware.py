"""Request-ID/access-log, body-size limit and Origin check middleware. Owner: M2.

Pure ASGI (not BaseHTTPMiddleware) so request bodies and streaming are not buffered twice.
Registered so that the request ID is outermost: every error response carries it.
"""

from __future__ import annotations

import re
import time
from typing import Any

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from ulid import ULID

from backend.app.api.errors import REQUEST_ID_HEADER, error_response
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.core.logging import get_logger

access_log = get_logger("andaaz.access")

MAX_BODY_BYTES = 256 * 1024
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# A caller-supplied request ID is echoed only if it is short and plain, so it cannot inject
# into headers or logs. Anything else is replaced with a fresh ULID.
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _request_id(scope: Scope) -> str:
    return str(scope.get("state", {}).get("request_id", "unknown"))


class RequestContextMiddleware:
    """Assigns X-Request-Id and writes one metrics-only access log line per request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        supplied = Headers(scope=scope).get(REQUEST_ID_HEADER.lower())
        request_id = supplied if supplied and _VALID_REQUEST_ID.fullmatch(supplied) else str(ULID())
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = Headers(raw=message["headers"])
                if REQUEST_ID_HEADER.lower() not in headers:
                    message["headers"] = [
                        *message["headers"],
                        (REQUEST_ID_HEADER.lower().encode(), request_id.encode()),
                    ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            route = scope.get("route")
            access_log.info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": scope["method"],
                    "route": getattr(route, "path", "unmatched"),  # template, never the raw path
                    "status": status,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                },
            )


class BodyLimitMiddleware:
    """Rejects JSON bodies above `max_bytes` with 400 invalid_request."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _too_large(self) -> ApiError:
        return ApiError(
            ErrorCode.INVALID_REQUEST,
            "The request body is too large.",
            details={"maxBytes": self.max_bytes},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_bytes:
            err = self._too_large()
            response = error_response(
                status=err.status,
                code=err.code,
                message=err.message,
                retryable=err.retryable,
                details=err.details,
                request_id=_request_id(scope),
            )
            await response(scope, receive, send)
            return

        received = 0

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # Raised inside the endpoint, so the ApiError handler builds the envelope.
                    raise self._too_large()
            return message

        await self.app(scope, counting_receive, send)


class OriginCheckMiddleware:
    """CSRF defence in depth: non-GET requests must carry Origin == APP_ORIGIN, else 403."""

    def __init__(self, app: ASGIApp, app_origin: str) -> None:
        self.app = app
        self.app_origin = app_origin.rstrip("/").lower()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _SAFE_METHODS:
            await self.app(scope, receive, send)
            return

        origin: Any = Headers(scope=scope).get("origin")
        if origin is None or str(origin).rstrip("/").lower() != self.app_origin:
            response = error_response(
                status=403,
                code=ErrorCode.INVALID_REQUEST,
                message="Request origin is not allowed.",
                retryable=False,
                request_id=_request_id(scope),
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
