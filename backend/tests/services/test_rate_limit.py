from __future__ import annotations

import pytest

from backend.app.services.rate_limit import TokenBucket


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_allows_capacity_then_reports_wait_and_refills() -> None:
    clock = Clock()
    bucket = TokenBucket(10, 60.0, clock=clock)
    assert [bucket.take("ip") for _ in range(10)] == [0] * 10
    assert bucket.take("ip") == 6  # one token per 6 s
    clock.t += 6
    assert bucket.take("ip") == 0
    assert bucket.take("ip") > 0


def test_keys_are_independent() -> None:
    bucket = TokenBucket(1, 60.0, clock=Clock())
    assert bucket.take("a") == 0
    assert bucket.take("a") > 0
    assert bucket.take("b") == 0


def test_memory_is_bounded() -> None:
    clock = Clock()
    bucket = TokenBucket(1, 1.0, max_keys=3, clock=clock)
    for i in range(10):
        clock.t += 0.1
        bucket.take(f"k{i}")
    assert len(bucket._buckets) <= 3


def test_rejects_bad_config() -> None:
    with pytest.raises(ValueError):
        TokenBucket(0, 60.0)
