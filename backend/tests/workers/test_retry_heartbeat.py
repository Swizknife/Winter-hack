import random
from typing import Any

import pytest

from backend.app.adapters.queue import QueueMessage
from backend.app.core.logging import JobLogger
from backend.app.workers.cleanup import delete_derived
from backend.app.workers.deps import ErrorCode, StageError
from backend.app.workers.heartbeat import Heartbeat
from backend.app.workers.retry import MAX_DELAY_S, backoff_delay, classify, with_retries
from backend.tests.workers.fakes import FakeQueue, FakeRepo, FakeStore, denied, throttle


def test_classify() -> None:
    assert classify(throttle()).code is ErrorCode.MODEL_THROTTLED
    assert classify(denied()).retryable is False
    assert classify(TimeoutError()).retryable is True
    assert classify(ValueError("secret detail")).message == "Unexpected processing error."


def test_backoff_is_bounded() -> None:
    rng = random.Random(1)  # noqa: S311 - deterministic test jitter
    assert all(0 <= backoff_delay(n, rng) <= MAX_DELAY_S for n in range(1, 20))


def test_retries_are_bounded() -> None:
    calls: list[int] = []

    def always_throttled() -> None:
        calls.append(1)
        raise throttle()

    with pytest.raises(StageError):
        with_retries(always_throttled, sleep=lambda _: None)
    assert len(calls) == 3  # 1 + STAGE_RETRIES


def test_heartbeat_renews_and_detects_lost_lease() -> None:
    repo, queue = FakeRepo(), FakeQueue()
    repo.add("job_01")
    repo.claim("job_01", "w1", 300)
    hb = Heartbeat(
        repo=repo,
        queue=queue,
        msg=QueueMessage("job_01", 1, "h", 1),
        worker_id="w1",
        lease_s=300,
        interval_s=60,
        log=JobLogger("job_01"),
    )
    hb.beat()
    assert queue.extended == 1 and not hb.lost.is_set()
    repo.rows["job_01"].lease_owner = "w2"  # another worker reclaimed it
    hb.beat()
    assert hb.lost.is_set() and queue.extended == 1


def test_heartbeat_thread_runs() -> None:
    repo, queue = FakeRepo(), FakeQueue()
    repo.add("job_01")
    repo.claim("job_01", "w1", 300)
    with Heartbeat(
        repo=repo,
        queue=queue,
        msg=QueueMessage("job_01", 1, "h", 1),
        worker_id="w1",
        lease_s=300,
        interval_s=0.01,
        log=JobLogger("job_01"),
    ):
        import time

        time.sleep(0.1)
    assert queue.extended >= 2


def test_delete_derived_keeps_source() -> None:
    store: Any = FakeStore(
        {
            "jobs/j/source/original.mov",
            "jobs/j/media/normalized.mp4",
            "jobs/j/exports/recipe_v1.md",
            "jobs/other/media/x",
        }
    )
    assert delete_derived(store, "j") == 2
    assert store.keys == {"jobs/j/source/original.mov", "jobs/other/media/x"}
