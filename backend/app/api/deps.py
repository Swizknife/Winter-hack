"""Shared FastAPI dependencies. Owner: M2.

Repositories are built on first use and kept on `app.state`, so boto3 clients are reused per
process and importing/creating the app never needs AWS. Tests may pre-set them on `app.state`.
"""

from __future__ import annotations

import threading

from fastapi import Request

from backend.app.core.settings import Settings
from backend.app.repositories.jobs import DynamoJobRepository, make_job_repository
from backend.app.repositories.owners import DynamoOwnerRepository, make_owner_repository
from backend.app.services.rate_limit import TokenBucket

_build_lock = threading.Lock()

SESSIONS_PER_IP_PER_MIN = 10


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
