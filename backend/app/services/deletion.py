"""DELETE /jobs/{id}: remove everything a job owns (API.md §2.13, SECURITY.md row 24). Owner: M2.

Order matters for retries: cancel -> Transcribe jobs -> S3 `jobs/{id}/` -> DynamoDB last. If any
step fails the job item still exists, so the user can simply DELETE again (every step is
idempotent).
"""

from __future__ import annotations

from typing import Any, Protocol

from botocore.exceptions import ClientError

from backend.app.adapters.aws.clients import client
from backend.app.contracts.enums import JobStatus
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import Job
from backend.app.contracts.ports import ObjectStore
from backend.app.contracts.state_machine import ACTIVE, InvalidStateTransition
from backend.app.core.logging import get_logger
from backend.app.core.settings import PipelineMode, Settings
from backend.app.pipeline.speech.transcribe import job_name
from backend.app.repositories.jobs import DynamoJobRepository

log = get_logger("andaaz.deletion")


class TranscribeCleaner(Protocol):
    def delete(self, job_id: str, attempts: int) -> None: ...


class NoTranscribe:
    """Fixture/local modes never create Amazon Transcribe jobs."""

    def delete(self, job_id: str, attempts: int) -> None:
        return None


class AwsTranscribeCleaner:
    """Deletes `andaaz-{jobId}-a{n}` for every attempt (M3's naming). Missing jobs are fine."""

    def __init__(self, settings: Settings, transcribe: Any | None = None) -> None:
        self._client = transcribe or client("transcribe", settings)

    def delete(self, job_id: str, attempts: int) -> None:
        for attempt in range(1, max(attempts, 1) + 1):
            try:
                self._client.delete_transcription_job(
                    TranscriptionJobName=job_name(job_id, attempt)
                )
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code")
                if code not in {"BadRequestException", "NotFoundException"}:
                    raise


def make_transcribe_cleaner(settings: Settings) -> TranscribeCleaner:
    if settings.pipeline_mode is PipelineMode.AWS:
        return AwsTranscribeCleaner(settings)
    return NoTranscribe()


class DeletionService:
    def __init__(
        self, *, jobs: DynamoJobRepository, store: ObjectStore, transcribe: TranscribeCleaner
    ) -> None:
        self._jobs = jobs
        self._store = store
        self._transcribe = transcribe

    def delete(self, job: Job) -> None:
        self._cancel_if_active(job)
        try:
            self._transcribe.delete(job.id, job.attempts)
            removed = self._store.delete_prefix(f"jobs/{job.id}/")
            self._jobs.delete_job(job.id)
        except (ClientError, ApiError) as exc:
            log.warning(
                "delete incomplete", extra={"job_id": job.id, "exc_type": type(exc).__name__}
            )
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                "Couldn't delete everything. Try again.",
                retryable=True,
                status=503,
            ) from None
        log.info("job deleted", extra={"job_id": job.id, "objects": removed})

    def _cancel_if_active(self, job: Job) -> None:
        """Stop the worker first, so it does not write new artifacts while we delete."""
        current: Job | None = job
        for _ in range(3):
            if current is None or current.status not in ACTIVE:
                return
            try:
                self._jobs.transition(job.id, current.status, JobStatus.CANCELLED)
                return
            except InvalidStateTransition:
                current = self._jobs.get(job.id)
