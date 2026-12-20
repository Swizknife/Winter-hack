"""In-memory JobRepository / store / stages for worker tests (no AWS)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from botocore.exceptions import ClientError

from backend.app.contracts.models import Consent, MediaInfo
from backend.app.workers.deps import (
    ALLOWED,
    InvalidStateTransition,
    Job,
    JobError,
    JobStatus,
    StageError,
    StageInfo,
    StageName,
    StageResult,
    Stages,
    StageState,
)


@dataclass
class Row:
    job: Job
    lease_owner: str | None = None
    lease_expires_at: float = 0.0


NOW = "2026-12-19T00:00:00Z"


def make_job(job_id: str, status: JobStatus = JobStatus.QUEUED, **kw: Any) -> Job:
    """A complete contract Job (every required field), as M2's repository returns it."""
    fields: dict[str, Any] = {
        "id": job_id,
        "status": status,
        "stage_progress": {},
        "error": None,
        "attempts": 1,
        "created_at": NOW,
        "updated_at": NOW,
        "current_recipe_version": None,
        "consent": Consent(given=True, at=NOW, version="2026-12-v1"),
        "media": MediaInfo(
            filename="halwa.mp4",
            content_type="video/mp4",
            size_bytes=1000,
            duration_s=None,
            video_codec=None,
            audio_codec=None,
        ),
    }
    fields.update(kw)
    return Job(**fields)


def done_info() -> StageInfo:
    return StageInfo(state=StageState.DONE, started_at=NOW, finished_at=NOW, detail="ok")


class FakeRepo:
    def __init__(self) -> None:
        self.rows: dict[str, Row] = {}
        self.lock = threading.Lock()
        self.history: list[tuple[str, str]] = []

    def add(self, job_id: str, status: JobStatus = JobStatus.QUEUED, **kw: Any) -> None:
        self.rows[job_id] = Row(make_job(job_id, status, **kw))

    def get(self, job_id: str) -> Job | None:
        row = self.rows.get(job_id)
        return row.job.model_copy(deep=True) if row else None

    def claim(self, job_id: str, worker_id: str, lease_s: int) -> Job | None:
        with self.lock:
            row = self.rows[job_id]
            # Same as M2's repository (DATABASE.md A6): nobody, not even the holder,
            # re-claims a live lease; claim moves QUEUED to TRANSCRIBING with the lease.
            if row.lease_owner is not None and row.lease_expires_at > time.time():
                return None
            row.lease_owner, row.lease_expires_at = worker_id, time.time() + lease_s
            if row.job.status is JobStatus.QUEUED:
                row.job = row.job.model_copy(update={"status": JobStatus.TRANSCRIBING})
            return row.job.model_copy(deep=True)

    def renew_lease(self, job_id: str, worker_id: str, lease_s: int) -> bool:
        with self.lock:
            row = self.rows[job_id]
            if row.lease_owner != worker_id:
                return False
            row.lease_expires_at = time.time() + lease_s
            return True

    def transition(
        self, job_id: str, expected: JobStatus, new: JobStatus, *, error: JobError | None = None
    ) -> Job:
        with self.lock:
            row = self.rows[job_id]
            if row.job.status is not expected or new not in ALLOWED[expected]:
                raise InvalidStateTransition(row.job.status, new)
            row.job = row.job.model_copy(update={"status": new, "error": error})
            self.history.append((expected.value, new.value))
            return row.job

    def set_stage(self, job_id: str, stage: StageName, info: StageInfo) -> None:
        with self.lock:
            row = self.rows[job_id]
            progress = {**row.job.stage_progress, stage: info}
            row.job = row.job.model_copy(update={"stage_progress": progress})


@dataclass
class FakeQueue:
    acked: list[str] = field(default_factory=list)
    extended: int = 0

    def ack(self, msg: Any) -> None:
        self.acked.append(msg.receipt_handle)

    def extend(self, msg: Any, visibility_s: int) -> None:
        self.extended += 1


@dataclass
class FakeStore:
    keys: set[str] = field(default_factory=set)

    def delete_prefix(self, prefix: str) -> int:
        gone = {k for k in self.keys if k.startswith(prefix)}
        self.keys -= gone
        return len(gone)


class FakeStages:
    """Records calls; individual stages can be told to fail, throttle or crash."""

    def __init__(self, needs_review: int = 1) -> None:
        self.calls: list[StageName] = []
        self.fail: dict[StageName, list[BaseException]] = {}
        self.on_call: dict[StageName, Any] = {}
        self.needs_review = needs_review
        self.lock = threading.Lock()

    def fn(self, name: StageName) -> Any:
        def run(ctx: Any) -> StageResult:
            with self.lock:
                self.calls.append(name)
                queued = self.fail.get(name)
                exc = queued.pop(0) if queued else None
            if name in self.on_call:
                self.on_call[name]()
            if exc is not None:
                raise exc
            metrics = (
                {"needs_review": float(self.needs_review)} if name is StageName.VALIDATE else {}
            )
            return StageResult(
                stage=name, artifact_keys=[f"k/{name.value}"], detail="ok", metrics=metrics
            )

        return run

    def stages(self) -> Stages:
        status = {
            StageName.NORMALIZE: JobStatus.TRANSCRIBING,
            StageName.TRANSCRIBE: JobStatus.TRANSCRIBING,
            StageName.FRAMES_COARSE: JobStatus.EXTRACTING,
            StageName.FRAMES_DENSE: JobStatus.EXTRACTING,
            StageName.SPEECH_NORMALIZE: JobStatus.ANALYZING,
            StageName.VISION: JobStatus.ANALYZING,
            StageName.ALIGN: JobStatus.ANALYZING,
            StageName.SYNTHESIZE: JobStatus.ANALYZING,
            StageName.VALIDATE: JobStatus.VALIDATING,
        }
        return [(n, status[n], self.fn(n)) for n in StageName]


def throttle() -> ClientError:
    return ClientError({"Error": {"Code": "ThrottlingException", "Message": "x"}}, "Converse")


def denied() -> ClientError:
    return ClientError({"Error": {"Code": "AccessDeniedException", "Message": "x"}}, "Converse")


def stage_error(retryable: bool = True) -> StageError:
    from backend.app.workers.deps import ErrorCode

    return StageError(ErrorCode.TRANSCRIPTION_FAILED, retryable, "Transcription failed.")
