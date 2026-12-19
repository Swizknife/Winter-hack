"""Internal seams. Canonical definition: docs/INTEGRATION_CONTRACT.md §8.

Owners of the implementations: ObjectStore/JobQueue -> M4 (adapters), JobRepository -> M2
(repositories/jobs.py), Transcriber/VisionModel/TextModel/Embedder -> M3 (pipeline).

Types owned by other members (Settings, CallBudget, JobLogger, VisionWindowInput/Output) are not
importable from here without creating a dependency on their packages, so they are typed ``Any``
until those modules exist. See backend/m2-work.md "Open items".
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from .enums import JobStatus, StageName
from .models import Job, JobError, JobList, Recipe, RecipeVersionSummary, StageInfo

# Placeholders for types owned by M3/M4 (see module docstring).
Settings = Any  # M4: backend/app/core/settings.py
CallBudget = Any  # M3: backend/app/pipeline/budget.py
JobLogger = Any  # M4: backend/app/core/logging.py
VisionWindowInput = Any  # M3: backend/app/pipeline/schemas/vision.py
VisionWindowOutput = Any  # M3: backend/app/pipeline/schemas/vision.py


@dataclass(frozen=True)
class QueueMessage:
    """One received queue message. Body on the wire is {"jobId": "job_...", "attempt": 1}."""

    job_id: str
    attempt: int
    receipt_handle: str  # opaque; only the queue adapter interprets it


class ObjectStore(Protocol):
    def put_json(self, key: str, obj: BaseModel | dict[str, Any]) -> None: ...
    def get_json(self, key: str) -> dict[str, Any]: ...
    def put_file(self, key: str, path: Path, content_type: str) -> None: ...
    def download(self, key: str, path: Path) -> None: ...
    def exists(self, key: str) -> bool: ...
    def head(self, key: str) -> dict[str, Any] | None: ...
    def presign_put(self, key: str, content_type: str, ttl_s: int) -> str: ...
    def presign_get(self, key: str, ttl_s: int) -> str: ...
    def delete_prefix(self, prefix: str) -> int: ...


class JobQueue(Protocol):
    def enqueue(self, job_id: str, attempt: int) -> None: ...
    def receive(self, wait_s: int) -> list[QueueMessage]: ...
    def extend(self, msg: QueueMessage, visibility_s: int) -> None: ...
    def ack(self, msg: QueueMessage) -> None: ...


class JobRepository(Protocol):
    """The ONLY DynamoDB job/recipe code in the repo (implemented in repositories/jobs.py)."""

    def create(self, job: Job, owner_hash: str) -> None: ...
    def get(self, job_id: str) -> Job | None: ...
    def get_for_owner(self, job_id: str, owner_hash: str) -> Job | None: ...
    def list_for_owner(self, owner_hash: str, limit: int, cursor: str | None) -> JobList: ...
    def transition(
        self, job_id: str, expected: JobStatus, new: JobStatus, *, error: JobError | None = None
    ) -> Job: ...
    def claim(self, job_id: str, worker_id: str, lease_s: int) -> Job | None: ...
    def renew_lease(self, job_id: str, worker_id: str, lease_s: int) -> bool: ...
    def set_stage(self, job_id: str, stage: StageName, info: StageInfo) -> None: ...
    def increment_attempts(self, job_id: str) -> int: ...
    def put_recipe_version(self, recipe: Recipe, expected_current: int | None) -> None: ...
    def get_recipe(self, job_id: str, version: int | None = None) -> Recipe | None: ...
    def list_recipe_versions(self, job_id: str) -> list[RecipeVersionSummary]: ...
    def delete_job(self, job_id: str) -> None: ...


class Transcriber(Protocol):
    def start(self, job_id: str, media_key: str, language_hint: str) -> str: ...
    def poll(
        self, transcription_job_name: str
    ) -> Literal["IN_PROGRESS", "COMPLETED", "FAILED"]: ...
    def fetch(self, transcription_job_name: str) -> dict[str, Any]: ...  # raw Transcribe JSON


class VisionModel(Protocol):
    def analyze_window(self, window: VisionWindowInput) -> VisionWindowOutput: ...


class TextModel(Protocol):
    def structured(
        self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str
    ) -> BaseModel: ...


class Embedder(Protocol):
    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...
    def embed_images(self, image_keys: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class StageContext:
    job: Job
    store: ObjectStore
    transcriber: Transcriber
    vision: VisionModel
    text_model: TextModel
    embedder: Embedder
    settings: Settings  # M4's core/settings.py
    workdir: Path  # per-job temp dir; worker deletes after run
    budget: CallBudget  # enforces MAX_* model-call and token caps
    log: JobLogger  # structured, redacting logger
    cancelled: Callable[[], bool]  # cooperative cancellation check


@dataclass(frozen=True)
class StageResult:
    stage: StageName
    artifact_keys: list[str]  # S3 keys written (immutable)
    detail: str  # user-safe progress text
    metrics: dict[str, float]  # counts, latency, tokens (no content)
