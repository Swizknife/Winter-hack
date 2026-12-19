"""Everything the worker needs from M2 (contracts, JobRepository) and M3 (stages). Owner: M4.

TEMPORARY SHIM: M2's `backend/app/contracts/` and M3's `backend/app/pipeline/stages.py` are not
merged yet. The types below copy INTEGRATION_CONTRACT §3, §4, §5.1, §8.1 and §8.2 exactly. When
the real modules land, replace this block with imports from them; nothing else in workers/ changes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

# ---------------------------------------------------------------- shim: contracts (M2)


class JobStatus(StrEnum):
    CREATED = "CREATED"
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    TRANSCRIBING = "TRANSCRIBING"
    EXTRACTING = "EXTRACTING"
    ANALYZING = "ANALYZING"
    VALIDATING = "VALIDATING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class StageName(StrEnum):
    NORMALIZE = "normalize"
    TRANSCRIBE = "transcribe"
    FRAMES_COARSE = "frames_coarse"
    FRAMES_DENSE = "frames_dense"
    SPEECH_NORMALIZE = "speech_normalize"
    VISION = "vision"
    ALIGN = "align"
    SYNTHESIZE = "synthesize"
    VALIDATE = "validate"


class StageState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class ErrorCode(StrEnum):
    PROCESSING_FAILED = "processing_failed"
    TRANSCRIPTION_FAILED = "transcription_failed"
    MODEL_THROTTLED = "model_throttled"
    INVALID_MEDIA = "invalid_media"
    INTERNAL_ERROR = "internal_error"


ALLOWED: dict[JobStatus, set[JobStatus]] = {
    JobStatus.CREATED: {JobStatus.UPLOADED, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.UPLOADED: {JobStatus.QUEUED, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.QUEUED: {JobStatus.TRANSCRIBING, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.TRANSCRIBING: {JobStatus.EXTRACTING, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.EXTRACTING: {JobStatus.ANALYZING, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.ANALYZING: {JobStatus.VALIDATING, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.VALIDATING: {
        JobStatus.NEEDS_REVIEW,
        JobStatus.READY,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    },
    JobStatus.NEEDS_REVIEW: {JobStatus.READY, JobStatus.CANCELLED},
    JobStatus.READY: set(),
    JobStatus.FAILED: {JobStatus.QUEUED},
    JobStatus.CANCELLED: set(),
}


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class JobError(_Model):
    code: ErrorCode
    stage: StageName | None
    retryable: bool
    message: str


class StageInfo(_Model):
    state: StageState
    started_at: str | None = None
    finished_at: str | None = None
    detail: str | None = None


class Job(_Model):
    """Subset of contract §5.1 Job that the worker reads."""

    id: str
    status: JobStatus
    stage_progress: dict[StageName, StageInfo] = {}
    error: JobError | None = None
    attempts: int = 0


class JobRepository(Protocol):
    """The JobRepository methods the worker uses (contract §8.1, M2)."""

    def get(self, job_id: str) -> Job | None: ...
    def claim(self, job_id: str, worker_id: str, lease_s: int) -> Job | None: ...
    def renew_lease(self, job_id: str, worker_id: str, lease_s: int) -> bool: ...
    def transition(
        self, job_id: str, expected: JobStatus, new: JobStatus, *, error: JobError | None = None
    ) -> Job: ...
    def set_stage(self, job_id: str, stage: StageName, info: StageInfo) -> None: ...


class InvalidStateTransition(Exception):  # noqa: N818 - name fixed by the contract
    """Raised by JobRepository.transition when the conditional update fails."""


# ---------------------------------------------------------------- shim: pipeline seam (M3)


class StageError(Exception):
    def __init__(self, code: ErrorCode, retryable: bool, message: str) -> None:
        super().__init__(message)
        self.code, self.retryable, self.message = code, retryable, message


@dataclass(frozen=True)
class StageResult:
    stage: StageName
    artifact_keys: list[str] = field(default_factory=list)
    detail: str = ""
    metrics: dict[str, float] = field(default_factory=dict)


StageFn = Callable[[Any], StageResult]  # Any = StageContext (built by the context factory)
Stages = list[tuple[StageName, JobStatus, StageFn]]
