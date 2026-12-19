"""Jobs service: create, start, list (API.md §2.2-§2.5). Owner: M2.

Routers stay thin; this module holds the rules. Storage goes through the repositories, S3 and
SQS through M4's ObjectStore / JobQueue ports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from ulid import ULID

from backend.app.contracts.enums import JobStatus, StageName, StageState
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import (
    Consent,
    CreateJobRequest,
    CreateJobResponse,
    Job,
    JobList,
    MediaInfo,
    StageInfo,
)
from backend.app.contracts.ports import JobQueue, ObjectStore
from backend.app.contracts.state_machine import InvalidStateTransition
from backend.app.core.logging import get_logger
from backend.app.core.settings import Settings
from backend.app.repositories.jobs import DynamoJobRepository, now_iso
from backend.app.repositories.owners import DynamoOwnerRepository
from backend.app.services.media_validation import (
    Prober,
    check_probe,
    sanitize_filename,
    source_key,
)

log = get_logger("andaaz.jobs")

PROBE_URL_TTL_S = 60


def new_job_id() -> str:
    return f"job_{str(ULID()).lower()}"


@dataclass(frozen=True)
class StartResult:
    job: Job
    started: bool  # False: the job was already past CREATED (idempotent 200)


class JobService:
    def __init__(
        self,
        *,
        settings: Settings,
        jobs: DynamoJobRepository,
        owners: DynamoOwnerRepository,
        store: ObjectStore,
        queue: JobQueue,
        prober: Prober,
    ) -> None:
        self._s = settings
        self._jobs = jobs
        self._owners = owners
        self._store = store
        self._queue = queue
        self._probe = prober

    # ------------------------------------------------------------------ POST /jobs
    def create(self, req: CreateJobRequest, owner_hash: str) -> CreateJobResponse:
        if req.consent is not True:
            raise ApiError(ErrorCode.INVALID_REQUEST, "Consent is required to process a video.")
        if req.size_bytes > self._s.max_upload_bytes:
            raise ApiError(
                ErrorCode.MEDIA_TOO_LARGE,
                f"This video is larger than {self._s.max_upload_mb} MB.",
                details={"maxMb": self._s.max_upload_mb},
            )
        if self._jobs.count_active_for_owner(owner_hash) >= self._s.max_active_jobs_per_owner:
            raise ApiError(
                ErrorCode.RATE_LIMITED,
                "Please wait for your current videos to finish processing.",
                details={"reason": "active_jobs", "retryAfterS": 30},
            )
        wait = self._owners.take_job_slot(owner_hash, self._s.rate_limit_jobs_per_hour)
        if wait:
            raise ApiError(
                ErrorCode.RATE_LIMITED,
                "You're making recipes quickly. Try again later.",
                details={"reason": "jobs_per_hour", "retryAfterS": wait},
            )

        now = now_iso()
        pending = StageInfo(
            state=StageState.PENDING, started_at=None, finished_at=None, detail=None
        )
        job = Job(
            id=new_job_id(),
            status=JobStatus.CREATED,
            stage_progress={s: pending for s in StageName},
            error=None,
            attempts=0,
            created_at=now,
            updated_at=now,
            current_recipe_version=None,
            consent=Consent(given=True, at=now, version=req.consent_version),
            media=MediaInfo(
                filename=sanitize_filename(req.filename),
                content_type=req.content_type,
                size_bytes=req.size_bytes,
                duration_s=None,
                video_codec=None,
                audio_codec=None,
            ),
            language_hint=req.language_hint,
        )
        self._jobs.create(job, owner_hash)
        key = source_key(job.id, req.content_type)
        url = self._store.presign_put(key, req.content_type, self._s.presign_ttl_s)
        log.info("job created", extra={"job_id": job.id})
        return CreateJobResponse(
            job=job,
            upload_url=url,
            upload_headers={"Content-Type": req.content_type},
            object_key=key,
        )

    # ------------------------------------------------------------------ POST /jobs/{id}/start
    def start(self, job: Job) -> StartResult:
        if job.status is JobStatus.UPLOADED:  # an earlier enqueue failed: retry it
            return StartResult(self._enqueue(job), True)
        if job.status is not JobStatus.CREATED:
            return StartResult(job, False)

        key = source_key(job.id, job.media.content_type)
        head = self._store.head(key)
        if head is None:
            if self._age_s(job) > self._s.presign_ttl_s:
                raise ApiError(ErrorCode.UPLOAD_EXPIRED, "Upload link expired. Start again.")
            raise ApiError(ErrorCode.UPLOAD_MISSING, "Upload didn't finish.", retryable=True)
        size = int(head.get("ContentLength", 0))
        if size > self._s.max_upload_bytes:
            self._store.delete_prefix(f"jobs/{job.id}/source/")
            raise ApiError(
                ErrorCode.MEDIA_TOO_LARGE,
                f"This video is larger than {self._s.max_upload_mb} MB.",
                details={"maxMb": self._s.max_upload_mb},
            )

        probe = self._probe(self._store.presign_get(key, PROBE_URL_TTL_S))
        check_probe(probe, min_s=self._s.min_duration_s, max_s=self._s.max_duration_s)
        media = job.media.model_copy(
            update={
                "size_bytes": size or job.media.size_bytes,
                "duration_s": round(probe.duration_s or 0.0, 3),
                "video_codec": probe.video_codec,
                "audio_codec": probe.audio_codec,
            }
        )
        try:
            uploaded = self._jobs.mark_uploaded(job.id, media)
        except InvalidStateTransition:  # a concurrent start won the race
            return StartResult(self._current(job.id), False)
        return StartResult(self._enqueue(uploaded), True)

    def _enqueue(self, job: Job) -> Job:
        """UPLOADED -> QUEUED, then exactly one message. Only the winner of the conditional
        transition sends; if sending fails the job goes back to UPLOADED (503, retryable)."""
        try:
            queued = self._jobs.transition(job.id, JobStatus.UPLOADED, JobStatus.QUEUED)
        except InvalidStateTransition:
            return self._current(job.id)
        attempt = queued.attempts + 1
        try:
            self._queue.enqueue(job.id, attempt)
        except Exception as exc:
            log.warning(
                "enqueue failed; reverted", extra={"job_id": job.id, "exc_type": type(exc).__name__}
            )
            self._jobs.revert_enqueue(job.id)
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                "Couldn't start processing. Try again.",
                retryable=True,
                status=503,
            ) from None
        self._jobs.increment_attempts(job.id)
        log.info("job queued", extra={"job_id": job.id, "attempt": attempt})
        return self._current(job.id)

    # ------------------------------------------------------------------ GET /jobs
    def list(self, owner_hash: str, limit: int, cursor: str | None) -> JobList:
        return self._jobs.list_for_owner(owner_hash, limit, cursor)

    # ------------------------------------------------------------------ helpers
    def _current(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Job not found.")
        return job

    @staticmethod
    def _age_s(job: Job) -> float:
        created = datetime.fromisoformat(job.created_at.replace("Z", "+00:00"))
        return (datetime.now(UTC) - created).total_seconds()
