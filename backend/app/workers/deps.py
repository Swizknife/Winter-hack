"""Everything the worker needs from M2 (contracts, JobRepository) and M3 (stages). Owner: M4.

Contract types come from M2's `backend/app/contracts/`. Only `StageError` is still a local copy:
it moves to M3's `backend.app.pipeline.context.StageError` once that is merged. Until then
`retry.classify` also accepts any exception shaped like it (code, retryable, message).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from backend.app.contracts.enums import JobStatus, StageName, StageState
from backend.app.contracts.errors import ErrorCode
from backend.app.contracts.models import Job, JobError, StageInfo
from backend.app.contracts.ports import JobRepository, StageResult
from backend.app.contracts.state_machine import ALLOWED, InvalidStateTransition

__all__ = [
    "ALLOWED",
    "ErrorCode",
    "InvalidStateTransition",
    "Job",
    "JobError",
    "JobRepository",
    "JobStatus",
    "StageError",
    "StageFn",
    "StageInfo",
    "StageName",
    "StageResult",
    "StageState",
    "Stages",
]

# ---------------------------------------------------------------- shim: pipeline seam (M3)


class StageError(Exception):
    def __init__(self, code: ErrorCode, retryable: bool, message: str) -> None:
        super().__init__(message)
        self.code, self.retryable, self.message = code, retryable, message


StageFn = Callable[[Any], StageResult]  # Any = StageContext (built by the context factory)
Stages = list[tuple[StageName, JobStatus, StageFn]]
