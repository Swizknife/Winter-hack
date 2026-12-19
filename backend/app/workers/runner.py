"""Worker runner: claim → heartbeat → checkpointed stages → final status. Owner: M4.

Implements ARCHITECTURE §4 and §8 and contract §4 / §8.2. Stage code (M3) never changes
job status; only this runner calls JobRepository.transition and set_stage.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from backend.app.adapters.queue import QueueMessage
from backend.app.core.logging import JobLogger
from backend.app.workers.cleanup import delete_derived
from backend.app.workers.deps import (
    ErrorCode,
    InvalidStateTransition,
    Job,
    JobError,
    JobRepository,
    JobStatus,
    StageError,
    StageFn,
    StageInfo,
    StageName,
    StageResult,
    Stages,
    StageState,
)
from backend.app.workers.heartbeat import Heartbeat
from backend.app.workers.retry import with_retries

ContextFactory = Callable[[Job, Path, JobLogger, Callable[[], bool]], Any]

LADDER = [
    JobStatus.QUEUED,
    JobStatus.TRANSCRIBING,
    JobStatus.EXTRACTING,
    JobStatus.ANALYZING,
    JobStatus.VALIDATING,
]
RUNNABLE = set(LADDER)
PARALLEL = {StageName.TRANSCRIBE, StageName.FRAMES_COARSE}  # run together (ARCHITECTURE §9)


class Outcome(StrEnum):
    FINISHED = "finished"  # NEEDS_REVIEW or READY
    FAILED = "failed"  # job marked FAILED
    CANCELLED = "cancelled"  # user cancelled; derived artifacts removed
    DROPPED = "dropped"  # duplicate / stale / unknown message, acked
    INTERRUPTED = "interrupted"  # lease lost or worker draining; message NOT acked


class _Stop(Exception):
    def __init__(self, outcome: Outcome) -> None:
        self.outcome = outcome


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Runner:
    def __init__(
        self,
        *,
        repo: JobRepository,
        queue: Any,
        store: Any,
        stages: Stages,
        context_factory: ContextFactory,
        worker_id: str,
        lease_s: int,
        heartbeat_s: float,
        max_attempts: int,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.repo, self.queue, self.store = repo, queue, store
        self.stages, self.context_factory = stages, context_factory
        self.worker_id, self.lease_s, self.heartbeat_s = worker_id, lease_s, heartbeat_s
        self.max_attempts, self.sleep = max_attempts, sleep
        self.draining = threading.Event()  # set on SIGTERM: stop at the next stage boundary

    # ------------------------------------------------------------------ entry point
    def handle(self, msg: QueueMessage) -> Outcome:
        log = JobLogger(msg.job_id)
        job = self.repo.get(msg.job_id)
        if job is None or job.status not in RUNNABLE:
            log.info("message dropped", reason="unknown or not runnable")
            self.queue.ack(msg)
            return Outcome.DROPPED

        if msg.receive_count > self.max_attempts:
            log.warning("poison message", receive_count=msg.receive_count)
            self._fail(
                job.id,
                job.status,
                StageError(ErrorCode.PROCESSING_FAILED, True, "Processing stopped repeatedly."),
                None,
                log,
            )
            self.queue.ack(msg)
            return Outcome.FAILED

        claimed = self.repo.claim(job.id, self.worker_id, self.lease_s)
        if claimed is None:
            log.info("message dropped", reason="live lease held by another worker")
            self.queue.ack(msg)
            return Outcome.DROPPED

        workdir = Path(tempfile.mkdtemp(prefix=f"{job.id}-"))
        try:
            with Heartbeat(
                repo=self.repo,
                queue=self.queue,
                msg=msg,
                worker_id=self.worker_id,
                lease_s=self.lease_s,
                interval_s=self.heartbeat_s,
                log=log,
            ) as hb:
                outcome = self._run(claimed, workdir, hb, log)
        except Exception:
            log.exception("runner error")
            if msg.receive_count >= self.max_attempts:
                current = self.repo.get(job.id)
                if current and current.status in RUNNABLE:
                    self._fail(
                        job.id,
                        current.status,
                        StageError(ErrorCode.INTERNAL_ERROR, True, "Unexpected processing error."),
                        None,
                        log,
                    )
                self.queue.ack(msg)
                return Outcome.FAILED
            raise  # not acked → SQS redelivers; the lease expires; another attempt resumes
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        if outcome is not Outcome.INTERRUPTED:
            self.queue.ack(msg)
        log.info("job handled", outcome=outcome.value)
        return outcome

    # ------------------------------------------------------------------ stage loop
    def _run(self, job: Job, workdir: Path, hb: Heartbeat, log: JobLogger) -> Outcome:
        status = job.status
        done = {n for n, i in job.stage_progress.items() if i.state is StageState.DONE}
        results: dict[StageName, StageResult] = {}

        def cancelled() -> bool:
            current = self.repo.get(job.id)
            return current is not None and current.status is JobStatus.CANCELLED

        ctx = self.context_factory(job, workdir, log, cancelled)
        try:
            for step in self._plan():
                self._checkpoint_boundary(job.id, hb, log)
                status = self._advance(job.id, status, step[0][1])
                todo = [(n, fn) for n, _, fn in step if n not in done]
                for name in [n for n, _, _ in step if n in done]:
                    log.info("stage skipped (checkpoint)", stage=name.value)
                try:
                    for name, result in self._run_step(job.id, todo, ctx, log):
                        results[name] = result
                        done.add(name)
                except StageError as err:
                    failed = getattr(err, "stage", None)
                    return self._fail(job.id, status, err, failed, log)
            self._checkpoint_boundary(job.id, hb, log)
            needs_review = results.get(StageName.VALIDATE)
            # A resumed job whose validate result is not in memory goes to review (safe default).
            final = (
                JobStatus.READY
                if needs_review is not None and needs_review.metrics.get("needs_review") == 0
                else JobStatus.NEEDS_REVIEW
            )
            self._advance(job.id, status, final)
            return Outcome.FINISHED
        except _Stop as stop:
            return stop.outcome

    def _plan(self) -> list[list[tuple[StageName, JobStatus, StageFn]]]:
        plan: list[list[tuple[StageName, JobStatus, StageFn]]] = []
        for stage in self.stages:
            if stage[0] in PARALLEL and plan and plan[-1][0][0] in PARALLEL:
                plan[-1].append(stage)
            else:
                plan.append([stage])
        return plan

    def _run_step(
        self, job_id: str, todo: list[tuple[StageName, StageFn]], ctx: Any, log: JobLogger
    ) -> list[tuple[StageName, StageResult]]:
        if len(todo) <= 1:
            return [(n, self._run_one(job_id, n, fn, ctx, log)) for n, fn in todo]
        with ThreadPoolExecutor(max_workers=len(todo)) as pool:
            futures = [(n, pool.submit(self._run_one, job_id, n, fn, ctx, log)) for n, fn in todo]
            out, first_error = [], None
            for name, fut in futures:
                try:
                    out.append((name, fut.result()))
                except StageError as err:
                    first_error = first_error or err
        if first_error:
            raise first_error
        return out

    def _run_one(
        self, job_id: str, name: StageName, fn: StageFn, ctx: Any, log: JobLogger
    ) -> StageResult:
        slog = log.bind(name.value)
        started = _now()
        self.repo.set_stage(
            job_id,
            name,
            StageInfo(state=StageState.RUNNING, started_at=started, finished_at=None, detail=None),
        )
        t0 = time.monotonic()
        try:
            result = with_retries(
                lambda: fn(ctx),
                sleep=self.sleep,
                on_retry=lambda n, e: slog.warning("stage retry", attempt=n, code=e.code.value),
            )
        except StageError as err:
            self.repo.set_stage(
                job_id,
                name,
                StageInfo(
                    state=StageState.FAILED,
                    started_at=started,
                    finished_at=_now(),
                    detail=err.message,
                ),
            )
            err.stage = name  # type: ignore[attr-defined]
            raise
        self.repo.set_stage(
            job_id,
            name,
            StageInfo(
                state=StageState.DONE, started_at=started, finished_at=_now(), detail=result.detail
            ),
        )
        slog.info(
            "stage done",
            latency_ms=round((time.monotonic() - t0) * 1000),
            artifacts=len(result.artifact_keys),
            **result.metrics,
        )
        return result

    # ------------------------------------------------------------------ status helpers
    def _checkpoint_boundary(self, job_id: str, hb: Heartbeat, log: JobLogger) -> None:
        if hb.lost.is_set():
            raise _Stop(Outcome.INTERRUPTED)
        current = self.repo.get(job_id)
        if current is not None and current.status is JobStatus.CANCELLED:
            raise _Stop(self._cancelled(job_id, log))
        if self.draining.is_set():
            log.info("worker draining; job left for another attempt")
            raise _Stop(Outcome.INTERRUPTED)

    def _cancelled(self, job_id: str, log: JobLogger) -> Outcome:
        """Remove derived media, audio and transcripts of a cancelled job; keep source/."""
        removed = delete_derived(self.store, job_id)
        log.info("job cancelled; derived artifacts removed", objects=removed)
        return Outcome.CANCELLED

    def _advance(self, job_id: str, current: JobStatus, target: JobStatus) -> JobStatus:
        """Move status forward one allowed step at a time until `target`."""
        while current is not target:
            if target in RUNNABLE:
                if LADDER.index(current) >= LADDER.index(target):
                    return current
                nxt = LADDER[LADDER.index(current) + 1]
            else:  # final: NEEDS_REVIEW / READY come straight after VALIDATING
                if current is not JobStatus.VALIDATING:
                    current = self._advance(job_id, current, JobStatus.VALIDATING)
                nxt = target
            try:
                self.repo.transition(job_id, current, nxt)
            except InvalidStateTransition:
                latest = self.repo.get(job_id)
                if latest is not None and latest.status is JobStatus.CANCELLED:
                    raise _Stop(self._cancelled(job_id, JobLogger(job_id))) from None
                if latest is not None and latest.status is nxt:  # claim already moved it
                    pass
                else:
                    raise
            current = nxt
        return current

    def _fail(
        self,
        job_id: str,
        status: JobStatus,
        err: StageError,
        stage: StageName | None,
        log: JobLogger,
    ) -> Outcome:
        error = JobError(code=err.code, stage=stage, retryable=err.retryable, message=err.message)
        try:
            self.repo.transition(job_id, status, JobStatus.FAILED, error=error)
        except InvalidStateTransition:
            latest = self.repo.get(job_id)
            if latest is not None and latest.status is JobStatus.CANCELLED:
                # cancelled while a stage ran (e.g. M3's StageCancelled): clean up all the same
                return self._cancelled(job_id, log)
            raise
        log.warning(
            "job failed",
            code=err.code.value,
            retryable=err.retryable,
            stage=stage.value if stage else None,
        )
        return Outcome.FAILED
