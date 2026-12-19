"""The single job state machine. Canonical definition: docs/INTEGRATION_CONTRACT.md §4.

The API and the worker both use this module; nothing else may decide whether a status change is
legal. Repositories apply the transition conditionally (`status = :expected`).
"""

from collections.abc import Mapping

from .enums import JobStatus as S
from .errors import ApiError, ErrorCode

ALLOWED: Mapping[S, frozenset[S]] = {
    S.CREATED: frozenset({S.UPLOADED, S.FAILED, S.CANCELLED}),
    S.UPLOADED: frozenset({S.QUEUED, S.FAILED, S.CANCELLED}),
    S.QUEUED: frozenset({S.TRANSCRIBING, S.FAILED, S.CANCELLED}),
    S.TRANSCRIBING: frozenset({S.EXTRACTING, S.FAILED, S.CANCELLED}),
    S.EXTRACTING: frozenset({S.ANALYZING, S.FAILED, S.CANCELLED}),
    S.ANALYZING: frozenset({S.VALIDATING, S.FAILED, S.CANCELLED}),
    S.VALIDATING: frozenset({S.NEEDS_REVIEW, S.READY, S.FAILED, S.CANCELLED}),
    S.NEEDS_REVIEW: frozenset({S.READY, S.CANCELLED}),
    S.READY: frozenset(),  # edits create recipe versions; status stays READY
    S.FAILED: frozenset({S.QUEUED}),  # only via POST /retry when retryable
    S.CANCELLED: frozenset(),
}

TERMINAL: frozenset[S] = frozenset(
    {S.READY, S.FAILED, S.CANCELLED}
)  # FAILED is terminal unless retried
ACTIVE: frozenset[S] = frozenset(
    {S.UPLOADED, S.QUEUED, S.TRANSCRIBING, S.EXTRACTING, S.ANALYZING, S.VALIDATING}
)


class InvalidStateTransition(ApiError):
    """409 invalid_state_transition."""

    def __init__(self, current: S, new: S) -> None:
        super().__init__(
            ErrorCode.INVALID_STATE_TRANSITION,
            f"This job cannot move from {current.value} to {new.value}.",
            details={"current": current.value, "requested": new.value},
        )
        self.current = current
        self.new = new


def can_transition(current: S, new: S) -> bool:
    return new in ALLOWED[current]


def check_transition(current: S, new: S) -> None:
    """Raise InvalidStateTransition unless current -> new is allowed."""
    if not can_transition(current, new):
        raise InvalidStateTransition(current, new)


def can_retry(*, status: S, retryable: bool, attempts: int, max_attempts: int) -> bool:
    """FAILED -> QUEUED only when the error is retryable and attempts < MAX_ATTEMPTS."""
    return status is S.FAILED and retryable and attempts < max_attempts
