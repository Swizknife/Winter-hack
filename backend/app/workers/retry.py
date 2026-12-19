"""Stage-level retry policy (ARCHITECTURE §8, SECURITY #16). Owner: M4.

botocore already retries each call (adaptive, max 3). On top, a stage gets at most
`STAGE_RETRIES` extra attempts with exponential backoff and full jitter.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError

from backend.app.workers.deps import ErrorCode, StageError

STAGE_RETRIES = 2
BASE_DELAY_S = 2.0
MAX_DELAY_S = 30.0

_THROTTLE = {
    "ThrottlingException",
    "TooManyRequestsException",
    "Throttling",
    "ServiceUnavailableException",
    "ModelNotReadyException",
    "RequestLimitExceeded",
}
_DENIED = {
    "AccessDenied",
    "AccessDeniedException",
    "UnrecognizedClientException",
    "ExpiredTokenException",
    "InvalidSignatureException",
}


def _looks_like_stage_error(exc: BaseException) -> bool:
    return all(hasattr(exc, a) for a in ("code", "retryable", "message")) and isinstance(
        getattr(exc, "retryable", None), bool
    )


def classify(exc: BaseException) -> StageError:
    """Turn any exception into a StageError with a user-safe message (no internals)."""
    if isinstance(exc, StageError):
        return exc
    if _looks_like_stage_error(exc):  # M3's pipeline.context.StageError (and StageCancelled)
        m3_code = ErrorCode(str(exc.code))  # type: ignore[attr-defined]
        return StageError(m3_code, bool(exc.retryable), str(exc.message))  # type: ignore[attr-defined]
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "")
        if code in _THROTTLE:
            return StageError(ErrorCode.MODEL_THROTTLED, True, "The AI service is busy.")
        if code in _DENIED:
            return StageError(ErrorCode.PROCESSING_FAILED, False, "Processing is not permitted.")
        return StageError(ErrorCode.PROCESSING_FAILED, True, "A cloud service call failed.")
    if isinstance(exc, (ConnectTimeoutError, ReadTimeoutError, TimeoutError)):
        return StageError(ErrorCode.PROCESSING_FAILED, True, "A service timed out.")
    return StageError(ErrorCode.INTERNAL_ERROR, True, "Unexpected processing error.")


def backoff_delay(attempt: int, rng: random.Random | None = None) -> float:
    """Full-jitter exponential backoff for retry number `attempt` (1-based)."""
    cap = min(MAX_DELAY_S, BASE_DELAY_S * 2 ** (attempt - 1))
    return (rng or random).uniform(0, cap)  # noqa: S311 - jitter, not crypto


def with_retries[T](
    fn: Callable[[], T],
    *,
    sleep: Callable[[float], None],
    retries: int = STAGE_RETRIES,
    on_retry: Callable[[int, StageError], None] | None = None,
) -> T:
    """Run fn; retry retryable failures up to `retries` times. Raises StageError at the end."""
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:  # classified below; nothing is swallowed
            err = classify(exc)
            if not err.retryable or attempt >= retries:
                raise err from exc
            attempt += 1
            if on_retry:
                on_retry(attempt, err)
            sleep(backoff_delay(attempt))
