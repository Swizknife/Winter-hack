"""Error codes and the API error type. Canonical definition: docs/INTEGRATION_CONTRACT.md §7."""

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    UNAUTHORIZED = "unauthorized"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    INVALID_MEDIA = "invalid_media"
    MEDIA_TOO_LARGE = "media_too_large"
    MEDIA_TOO_LONG = "media_too_long"
    MEDIA_TOO_SHORT = "media_too_short"
    UNSUPPORTED_CODEC = "unsupported_codec"
    UPLOAD_MISSING = "upload_missing"
    UPLOAD_EXPIRED = "upload_expired"
    INVALID_STATE_TRANSITION = "invalid_state_transition"
    VERSION_CONFLICT = "version_conflict"
    PROCESSING_FAILED = "processing_failed"
    TRANSCRIPTION_FAILED = "transcription_failed"
    MODEL_THROTTLED = "model_throttled"
    EXPORT_FAILED = "export_failed"
    INTERNAL_ERROR = "internal_error"


# code -> (HTTP status, default retryable). Source: INTEGRATION_CONTRACT §7 table.
# processing_failed / transcription_failed / model_throttled normally appear only in Job.error;
# if one is ever raised as an ApiError it maps to 500.
ERROR_HTTP: dict[ErrorCode, tuple[int, bool]] = {
    ErrorCode.INVALID_REQUEST: (400, False),
    ErrorCode.UNAUTHORIZED: (401, False),
    ErrorCode.NOT_FOUND: (404, False),
    ErrorCode.RATE_LIMITED: (429, True),
    ErrorCode.INVALID_MEDIA: (422, False),
    ErrorCode.MEDIA_TOO_LARGE: (413, False),
    ErrorCode.MEDIA_TOO_LONG: (422, False),
    ErrorCode.MEDIA_TOO_SHORT: (422, False),
    ErrorCode.UNSUPPORTED_CODEC: (422, False),
    ErrorCode.UPLOAD_MISSING: (409, True),
    ErrorCode.UPLOAD_EXPIRED: (410, False),
    ErrorCode.INVALID_STATE_TRANSITION: (409, False),
    ErrorCode.VERSION_CONFLICT: (409, False),
    ErrorCode.PROCESSING_FAILED: (500, False),
    ErrorCode.TRANSCRIPTION_FAILED: (500, True),
    ErrorCode.MODEL_THROTTLED: (500, True),
    ErrorCode.EXPORT_FAILED: (500, True),
    ErrorCode.INTERNAL_ERROR: (500, True),
}


class ApiError(Exception):
    """Raised anywhere in services/repositories; mapped to the error envelope by api/errors.py.

    `message` must be user-safe: no stack traces, ARNs, presigned URLs, model IDs or prompt text.
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        retryable: bool | None = None,
        details: dict[str, Any] | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        default_status, default_retryable = ERROR_HTTP[code]
        self.code = code
        self.message = message
        self.retryable = default_retryable if retryable is None else retryable
        self.details: dict[str, Any] = details or {}
        self.status = default_status if status is None else status
