"""Job state machine: contract §4. Property test over every (current, new) pair."""

import itertools

import pytest

from backend.app.contracts.enums import JobStatus as S
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.state_machine import (
    ACTIVE,
    ALLOWED,
    TERMINAL,
    InvalidStateTransition,
    can_retry,
    can_transition,
    check_transition,
)

# The happy path and the exceptions, written independently of ALLOWED so a typo there is caught.
EXPECTED_ALLOWED = {
    (S.CREATED, S.UPLOADED),
    (S.UPLOADED, S.QUEUED),
    (S.QUEUED, S.TRANSCRIBING),
    (S.TRANSCRIBING, S.EXTRACTING),
    (S.EXTRACTING, S.ANALYZING),
    (S.ANALYZING, S.VALIDATING),
    (S.VALIDATING, S.NEEDS_REVIEW),
    (S.VALIDATING, S.READY),
    (S.NEEDS_REVIEW, S.READY),
    (S.FAILED, S.QUEUED),
}
CAN_FAIL = {
    S.CREATED,
    S.UPLOADED,
    S.QUEUED,
    S.TRANSCRIBING,
    S.EXTRACTING,
    S.ANALYZING,
    S.VALIDATING,
}
CAN_CANCEL = CAN_FAIL | {S.NEEDS_REVIEW}
EXPECTED_ALLOWED |= {(s, S.FAILED) for s in CAN_FAIL} | {(s, S.CANCELLED) for s in CAN_CANCEL}


@pytest.mark.parametrize("current,new", list(itertools.product(S, S)))
def test_every_pair(current, new):
    expected = (current, new) in EXPECTED_ALLOWED
    assert can_transition(current, new) is expected
    if expected:
        check_transition(current, new)
    else:
        with pytest.raises(InvalidStateTransition) as exc:
            check_transition(current, new)
        assert exc.value.code is ErrorCode.INVALID_STATE_TRANSITION and exc.value.status == 409
        assert exc.value.details == {"current": current.value, "requested": new.value}


def test_table_covers_every_status():
    assert set(ALLOWED) == set(S)


def test_ready_and_cancelled_are_dead_ends():
    assert ALLOWED[S.READY] == frozenset() and ALLOWED[S.CANCELLED] == frozenset()


def test_failed_only_goes_back_to_queued():
    assert ALLOWED[S.FAILED] == frozenset({S.QUEUED})


def test_terminal_and_active_sets():
    assert TERMINAL == {S.READY, S.FAILED, S.CANCELLED}
    assert ACTIVE == {S.UPLOADED, S.QUEUED, S.TRANSCRIBING, S.EXTRACTING, S.ANALYZING, S.VALIDATING}
    assert not (ACTIVE & TERMINAL)


def test_invalid_transition_is_an_api_error():
    assert issubclass(InvalidStateTransition, ApiError)


@pytest.mark.parametrize(
    "status,retryable,attempts,expected",
    [
        (S.FAILED, True, 0, True),
        (S.FAILED, True, 2, True),
        (S.FAILED, True, 3, False),
        (S.FAILED, False, 0, False),
        (S.READY, True, 0, False),
        (S.CANCELLED, True, 0, False),
        (S.QUEUED, True, 0, False),
    ],
)
def test_can_retry(status, retryable, attempts, expected):
    assert (
        can_retry(status=status, retryable=retryable, attempts=attempts, max_attempts=3) is expected
    )
