"""Error envelope and global exception handlers (INTEGRATION_CONTRACT §7). Owner: M2.

Every response body for a failure is {"error": {code, message, retryable, details, requestId}}.
Messages are fixed, user-safe text: no stack traces, ARNs, presigned URLs or input values.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import ErrorBody, ErrorResponse
from backend.app.core.logging import get_logger

log = get_logger("andaaz.api")

REQUEST_ID_HEADER = "X-Request-Id"

_THROTTLE_CODES = frozenset(
    {
        "ThrottlingException",
        "Throttling",
        "ThrottledException",
        "ProvisionedThroughputExceededException",
        "RequestLimitExceeded",
        "TooManyRequestsException",
        "SlowDown",
    }
)


def request_id_of(request: Request) -> str:
    return str(request.scope.get("state", {}).get("request_id", "unknown"))


def error_response(
    *,
    status: int,
    code: ErrorCode,
    message: str,
    retryable: bool,
    request_id: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            retryable=retryable,
            details=details or {},
            request_id=request_id,
        )
    )
    return JSONResponse(
        body.model_dump(by_alias=True, mode="json"),
        status_code=status,
        headers={REQUEST_ID_HEADER: request_id, **(headers or {})},
    )


async def _api_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    headers = {}
    retry_after = exc.details.get("retryAfterS")
    if exc.status == 429 and isinstance(retry_after, int):
        headers["Retry-After"] = str(retry_after)
    return error_response(
        status=exc.status,
        code=exc.code,
        message=exc.message,
        retryable=exc.retryable,
        details=exc.details,
        request_id=request_id_of(request),
        headers=headers,
    )


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Only where and why. The submitted value is never echoed back.
    fields = [
        {"loc": [str(p) for p in e.get("loc", ())], "msg": str(e.get("msg", "")), "type": e["type"]}
        for e in exc.errors()
    ]
    return error_response(
        status=400,
        code=ErrorCode.INVALID_REQUEST,
        message="The request is not valid.",
        retryable=False,
        details={"fields": fields},
        request_id=request_id_of(request),
    )


async def _http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if isinstance(exc.__cause__, ApiError):
        # FastAPI rewraps anything raised while reading a typed body (e.g. our size limit).
        return await _api_error(request, exc.__cause__)
    if exc.status_code == 404:
        code, message = ErrorCode.NOT_FOUND, "Resource not found."
    else:
        code, message = ErrorCode.INVALID_REQUEST, "The request cannot be handled."
    return error_response(
        status=exc.status_code,
        code=code,
        message=message,
        retryable=False,
        request_id=request_id_of(request),
    )


async def _client_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ClientError)
    aws_code = str(exc.response.get("Error", {}).get("Code", "Unknown"))
    # Code and operation only: the AWS message can carry ARNs and resource names.
    log.warning(
        "aws client error",
        extra={
            "aws_code": aws_code,
            "operation": exc.operation_name,
            "request_id": request_id_of(request),
        },
    )
    if aws_code in _THROTTLE_CODES:
        return error_response(
            status=503,
            code=ErrorCode.INTERNAL_ERROR,
            message="The service is busy. Please try again shortly.",
            retryable=True,
            request_id=request_id_of(request),
        )
    return _internal(request)


async def _botocore_error(request: Request, exc: Exception) -> JSONResponse:
    log.warning(
        "aws connectivity error",
        extra={"exc_type": type(exc).__name__, "request_id": request_id_of(request)},
    )
    return error_response(
        status=503,
        code=ErrorCode.INTERNAL_ERROR,
        message="A dependency is unavailable. Please try again shortly.",
        retryable=True,
        request_id=request_id_of(request),
    )


def _internal(request: Request) -> JSONResponse:
    return error_response(
        status=500,
        code=ErrorCode.INTERNAL_ERROR,
        message="Something went wrong on our side.",
        retryable=False,
        request_id=request_id_of(request),
    )


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    log.error(
        "unhandled error",
        extra={"exc_type": type(exc).__name__, "request_id": request_id_of(request)},
    )
    return _internal(request)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(ClientError, _client_error)
    app.add_exception_handler(BotoCoreError, _botocore_error)
    app.add_exception_handler(Exception, _unhandled)
