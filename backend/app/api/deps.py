"""Shared FastAPI dependencies. Owner: M2.

Repositories are built on first use and kept on `app.state`, so boto3 clients are reused per
process and importing/creating the app never needs AWS. Tests may pre-set them on `app.state`.
"""

from __future__ import annotations

import threading
from typing import Annotated

from fastapi import Depends, Request

from backend.app.adapters.factory import make_job_queue, make_object_store
from backend.app.contracts.ports import JobQueue, ObjectStore
from backend.app.core.settings import Settings
from backend.app.repositories.jobs import DynamoJobRepository, make_job_repository
from backend.app.repositories.owners import DynamoOwnerRepository, make_owner_repository
from backend.app.services.deletion import (
    DeletionService,
    TranscribeCleaner,
    make_transcribe_cleaner,
)
from backend.app.services.jobs import JobService
from backend.app.services.media_validation import Prober, ffprobe
from backend.app.services.rate_limit import TokenBucket
from backend.app.services.recipes import RecipeService

_build_lock = threading.Lock()

SESSIONS_PER_IP_PER_MIN = 10
REQUESTS_PER_OWNER_PER_MIN = 120


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_job_repository(request: Request) -> DynamoJobRepository:
    state = request.app.state
    with _build_lock:
        if getattr(state, "job_repo", None) is None:
            state.job_repo = make_job_repository(state.settings)
    repo: DynamoJobRepository = state.job_repo
    return repo


def get_owner_repository(request: Request) -> DynamoOwnerRepository:
    state = request.app.state
    with _build_lock:
        if getattr(state, "owner_repo", None) is None:
            state.owner_repo = make_owner_repository(state.settings)
    repo: DynamoOwnerRepository = state.owner_repo
    return repo


def get_session_limiter(request: Request) -> TokenBucket:
    state = request.app.state
    with _build_lock:
        if getattr(state, "session_limiter", None) is None:
            state.session_limiter = TokenBucket(SESSIONS_PER_IP_PER_MIN, 60.0)
    limiter: TokenBucket = state.session_limiter
    return limiter


def get_owner_limiter(request: Request) -> TokenBucket:
    state = request.app.state
    with _build_lock:
        if getattr(state, "owner_limiter", None) is None:
            state.owner_limiter = TokenBucket(REQUESTS_PER_OWNER_PER_MIN, 60.0)
    limiter: TokenBucket = state.owner_limiter
    return limiter


def get_object_store(request: Request) -> ObjectStore:
    state = request.app.state
    with _build_lock:
        if getattr(state, "object_store", None) is None:
            state.object_store = make_object_store(state.settings)
    store: ObjectStore = state.object_store
    return store


def get_job_queue(request: Request) -> JobQueue:
    state = request.app.state
    with _build_lock:
        if getattr(state, "job_queue", None) is None:
            state.job_queue = make_job_queue(state.settings)
    queue: JobQueue = state.job_queue
    return queue


def get_prober(request: Request) -> Prober:
    prober: Prober = getattr(request.app.state, "prober", None) or ffprobe
    return prober


def get_job_service(
    request: Request,
    jobs: Annotated[DynamoJobRepository, Depends(get_job_repository)],
    owners: Annotated[DynamoOwnerRepository, Depends(get_owner_repository)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    queue: Annotated[JobQueue, Depends(get_job_queue)],
    prober: Annotated[Prober, Depends(get_prober)],
) -> JobService:
    return JobService(
        settings=request.app.state.settings,
        jobs=jobs,
        owners=owners,
        store=store,
        queue=queue,
        prober=prober,
    )


def get_recipe_service(
    jobs: Annotated[DynamoJobRepository, Depends(get_job_repository)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
) -> RecipeService:
    return RecipeService(jobs=jobs, store=store)


def get_deletion_service(
    request: Request,
    jobs: Annotated[DynamoJobRepository, Depends(get_job_repository)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
) -> DeletionService:
    state = request.app.state
    with _build_lock:
        if getattr(state, "transcribe_cleaner", None) is None:
            state.transcribe_cleaner = make_transcribe_cleaner(state.settings)
    cleaner: TranscribeCleaner = state.transcribe_cleaner
    return DeletionService(jobs=jobs, store=store, transcribe=cleaner)
