"""Stage helpers owned by M3 (docs/AI_PIPELINE.md §1): StageError, StageOutcome, CallBudget.

INTEGRATION_CONTRACT §8.2 rule 3: stages raise only ``StageError(code, retryable, message)``, or let
botocore
throttling errors through for the runner's retry policy.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Literal

from backend.app.contracts.errors import ErrorCode


class StageError(Exception):
    """A stage failure the runner records in ``Job.error``.

    ``message`` is shown to users: no stack traces, URLs, keys, model IDs or prompt text.
    ``log_detail`` is for the redacting job logger only (already sanitized) and is never shown to
    users.
    """

    def __init__(
        self, code: str, retryable: bool, message: str, *, log_detail: str | None = None
    ) -> None:
        super().__init__(message)
        self.code = ErrorCode(code)  # ValueError when the contract has no such code
        self.retryable = retryable
        self.message = message
        self.log_detail = log_detail


def require_consent(given: bool) -> None:
    """Nothing of a video is sent to a model or another service without it (SECURITY.md row 12)."""
    if not given:
        raise StageError(
            "invalid_request", False, "Consent is required before the video is processed."
        )


class StageCancelled(StageError):
    """The job was cancelled while a stage was waiting. The runner sees status CANCELLED and records
    no error."""

    def __init__(self, message: str = "Cancelled.") -> None:
        super().__init__("processing_failed", False, message)


@dataclass(frozen=True)
class StageOutcome:
    """What a ``run_*`` wrapper turns into M2's StageResult."""

    artifact_keys: list[str]
    detail: str  # user-safe
    metrics: dict[str, float] = field(default_factory=dict)  # counts and timings only, never text


CallKind = Literal["llm", "vision"]


class CallBudget:
    """Per-job model-call caps (docs/MODEL_STRATEGY.md §5). Thread-safe, because vision windows run
    concurrently.

    A stage calls ``take(kind)`` right before each model call and skips the call when it returns
    False. What is skipped is recorded as not analyzed; it never fails the job. A stage that takes
    calls ahead and then stops before making them gives them back, so its retry can make them.
    """

    def __init__(
        self, *, max_llm_calls: int = 8, max_vision_calls: int = 40, max_output_tokens: int = 16000
    ) -> None:
        if min(max_llm_calls, max_vision_calls, max_output_tokens) < 0:
            raise ValueError("budget limits must be >= 0")
        self.limits: dict[CallKind, int] = {"llm": max_llm_calls, "vision": max_vision_calls}
        self.max_output_tokens = max_output_tokens
        self._used: dict[CallKind, int] = {"llm": 0, "vision": 0}
        self._lock = threading.Lock()

    def take(self, kind: CallKind) -> bool:
        with self._lock:
            if self._used[kind] >= self.limits[kind]:
                return False
            self._used[kind] += 1
            return True

    def give_back(self, kind: CallKind, n: int) -> None:
        """Return ``n`` calls that were taken and never made."""
        with self._lock:
            if not 0 <= n <= self._used[kind]:
                raise ValueError("cannot give back more calls than were taken")
            self._used[kind] -= n

    def used(self, kind: CallKind) -> int:
        with self._lock:
            return self._used[kind]

    def remaining(self, kind: CallKind) -> int:
        with self._lock:
            return self.limits[kind] - self._used[kind]
