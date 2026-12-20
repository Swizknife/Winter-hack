from pathlib import Path
from typing import Any

import pytest

from backend.app.adapters.queue import QueueMessage
from backend.app.workers.deps import ErrorCode, JobStatus, StageName, StageState
from backend.app.workers.runner import Outcome, Runner
from backend.tests.workers.fakes import (
    FakeQueue,
    FakeRepo,
    FakeStages,
    FakeStore,
    denied,
    done_info,
    stage_error,
    throttle,
)

JOB = "job_01TEST"
workdirs: list[Path] = []


def ctx_factory(job: Any, workdir: Path, log: Any, cancelled: Any) -> dict[str, Any]:
    workdirs.append(workdir)
    assert workdir.is_dir()
    return {"job": job, "workdir": workdir, "cancelled": cancelled}


def make(
    repo: FakeRepo, stages: FakeStages, *, worker: str = "w1", store: FakeStore | None = None
) -> tuple[Runner, FakeQueue]:
    queue = FakeQueue()
    sleeps: list[float] = []
    runner = Runner(
        repo=repo,
        queue=queue,
        store=store or FakeStore(),
        stages=stages.stages(),
        context_factory=ctx_factory,
        worker_id=worker,
        lease_s=300,
        heartbeat_s=60,
        max_attempts=3,
        sleep=sleeps.append,
    )
    return runner, queue


def msg(receive_count: int = 1, handle: str = "h1") -> QueueMessage:
    return QueueMessage(JOB, 1, handle, receive_count)


def test_happy_path_reaches_needs_review_and_cleans_workdir() -> None:
    repo, stages = FakeRepo(), FakeStages(needs_review=1)
    repo.add(JOB)
    runner, queue = make(repo, stages)
    assert runner.handle(msg()) is Outcome.FINISHED
    job = repo.get(JOB)
    assert job and job.status is JobStatus.NEEDS_REVIEW
    assert sorted(stages.calls) == sorted(StageName)  # every stage once
    assert all(i.state is StageState.DONE for i in job.stage_progress.values())
    # claim itself moves QUEUED -> TRANSCRIBING (DATABASE.md A6), so transitions start after it
    assert [h[1] for h in repo.history] == [
        "EXTRACTING",
        "ANALYZING",
        "VALIDATING",
        "NEEDS_REVIEW",
    ]
    assert queue.acked == ["h1"]
    assert not workdirs[-1].exists()


def test_no_blocking_clarifications_goes_ready() -> None:
    repo, stages = FakeRepo(), FakeStages(needs_review=0)
    repo.add(JOB)
    runner, _ = make(repo, stages)
    runner.handle(msg())
    assert repo.get(JOB).status is JobStatus.READY  # type: ignore[union-attr]


def test_duplicate_delivery_with_live_lease_is_dropped() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    assert repo.claim(JOB, "other-worker", 300)
    runner, queue = make(repo, stages)
    assert runner.handle(msg()) is Outcome.DROPPED
    assert stages.calls == [] and queue.acked == ["h1"]


def test_expired_lease_is_reclaimed() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    repo.claim(JOB, "dead-worker", 300)
    repo.rows[JOB].lease_expires_at = 0  # expired
    runner, _ = make(repo, stages)
    assert runner.handle(msg(receive_count=2)) is Outcome.FINISHED


def test_crash_after_vision_resumes_without_repeating_vision() -> None:
    repo, stages = FakeRepo(), FakeStages()
    done = done_info()
    finished = [
        StageName.NORMALIZE,
        StageName.TRANSCRIBE,
        StageName.FRAMES_COARSE,
        StageName.FRAMES_DENSE,
        StageName.SPEECH_NORMALIZE,
        StageName.VISION,
    ]
    repo.add(JOB, status=JobStatus.ANALYZING, stage_progress={n: done for n in finished})
    runner, _ = make(repo, stages)
    assert runner.handle(msg(receive_count=2)) is Outcome.FINISHED
    assert StageName.VISION not in stages.calls
    assert stages.calls == [StageName.ALIGN, StageName.SYNTHESIZE, StageName.VALIDATE]


def test_throttling_backs_off_then_succeeds() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    stages.fail[StageName.VISION] = [throttle(), throttle()]
    runner, _ = make(repo, stages)
    assert runner.handle(msg()) is Outcome.FINISHED
    assert stages.calls.count(StageName.VISION) == 3


def test_throttling_exhausted_fails_retryable() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    stages.fail[StageName.VISION] = [throttle()] * 3
    runner, queue = make(repo, stages)
    assert runner.handle(msg()) is Outcome.FAILED
    job = repo.get(JOB)
    assert job and job.status is JobStatus.FAILED and job.error
    assert job.error.code is ErrorCode.MODEL_THROTTLED and job.error.retryable
    assert job.error.stage is StageName.VISION
    assert job.stage_progress[StageName.VISION].state is StageState.FAILED
    assert queue.acked == ["h1"]


def test_access_denied_fails_without_retry() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    stages.fail[StageName.NORMALIZE] = [denied()]
    runner, _ = make(repo, stages)
    assert runner.handle(msg()) is Outcome.FAILED
    job = repo.get(JOB)
    assert job and job.error and job.error.retryable is False
    assert stages.calls.count(StageName.NORMALIZE) == 1


def test_transcribe_failure_in_parallel_step() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    stages.fail[StageName.TRANSCRIBE] = [stage_error(retryable=False)]
    runner, _ = make(repo, stages)
    assert runner.handle(msg()) is Outcome.FAILED
    job = repo.get(JOB)
    assert job and job.error and job.error.code is ErrorCode.TRANSCRIPTION_FAILED
    assert StageName.FRAMES_COARSE in stages.calls  # ran alongside transcribe


def test_cancel_stops_at_boundary_and_keeps_source() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    store = FakeStore(
        {
            f"jobs/{JOB}/source/original.mp4",
            f"jobs/{JOB}/frames/f-000000.jpg",
            f"jobs/{JOB}/artifacts/transcript.json",
        }
    )

    def cancel() -> None:
        repo.rows[JOB].job = repo.rows[JOB].job.model_copy(update={"status": JobStatus.CANCELLED})

    stages.on_call[StageName.FRAMES_DENSE] = cancel
    runner, queue = make(repo, stages, store=store)
    assert runner.handle(msg()) is Outcome.CANCELLED
    assert StageName.VISION not in stages.calls
    assert store.keys == {f"jobs/{JOB}/source/original.mp4"}
    assert queue.acked == ["h1"]


def test_poison_message_marks_failed() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB, status=JobStatus.EXTRACTING)
    runner, queue = make(repo, stages)
    assert runner.handle(msg(receive_count=4)) is Outcome.FAILED
    assert repo.get(JOB).status is JobStatus.FAILED  # type: ignore[union-attr]
    assert stages.calls == [] and queue.acked == ["h1"]


@pytest.mark.parametrize("status", [JobStatus.READY, JobStatus.CANCELLED, JobStatus.CREATED])
def test_non_runnable_job_is_dropped(status: JobStatus) -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB, status=status)
    runner, queue = make(repo, stages)
    assert runner.handle(msg()) is Outcome.DROPPED
    assert stages.calls == [] and queue.acked == ["h1"]


def test_unexpected_crash_is_not_acked_until_last_attempt() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    runner, queue = make(repo, stages)
    runner.repo.set_stage = None  # type: ignore[method-assign,assignment]  # repo outage
    with pytest.raises(TypeError):
        runner.handle(msg(receive_count=1))
    assert queue.acked == []  # SQS will redeliver


def test_drain_leaves_job_for_another_worker() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    runner, queue = make(repo, stages)
    stages.on_call[StageName.NORMALIZE] = runner.draining.set
    assert runner.handle(msg()) is Outcome.INTERRUPTED
    assert queue.acked == []
    assert repo.get(JOB).status is JobStatus.TRANSCRIBING  # type: ignore[union-attr]


class M3StageError(Exception):
    """Same shape as backend.app.pipeline.context.StageError (code given as a string)."""

    def __init__(self, code: str, retryable: bool, message: str) -> None:
        super().__init__(message)
        self.code, self.retryable, self.message = code, retryable, message


def test_m3_stage_error_fails_job_with_its_code() -> None:
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    stages.fail[StageName.VISION] = [M3StageError("processing_failed", False, "No frames.")]
    runner, queue = make(repo, stages)
    assert runner.handle(msg()) is Outcome.FAILED
    job = repo.get(JOB)
    assert job and job.status is JobStatus.FAILED and job.error
    assert job.error.code.value == "processing_failed" and job.error.message == "No frames."
    assert queue.acked == ["h1"]


def test_cancel_inside_a_stage_still_removes_audio_and_transcript() -> None:
    """M3's StageCancelled is raised mid-stage; cleanup must still run (not only at a boundary)."""
    repo, stages = FakeRepo(), FakeStages()
    repo.add(JOB)
    store = FakeStore(
        {
            f"jobs/{JOB}/source/original.mp4",
            f"jobs/{JOB}/media/audio.flac",
            f"jobs/{JOB}/transcribe/raw.json",
            f"jobs/{JOB}/artifacts/transcript.json",
        }
    )

    def cancel() -> None:
        repo.rows[JOB].job = repo.rows[JOB].job.model_copy(update={"status": JobStatus.CANCELLED})

    stages.on_call[StageName.TRANSCRIBE] = cancel
    stages.fail[StageName.TRANSCRIBE] = [M3StageError("processing_failed", False, "Cancelled.")]
    runner, queue = make(repo, stages, store=store)
    assert runner.handle(msg()) is Outcome.CANCELLED
    assert store.keys == {f"jobs/{JOB}/source/original.mp4"}
    job = repo.get(JOB)
    assert job and job.status is JobStatus.CANCELLED and job.error is None
    assert queue.acked == ["h1"]
