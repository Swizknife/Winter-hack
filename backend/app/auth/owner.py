"""Anonymous owner sessions and per-owner access control (API.md §1, SECURITY.md row 3). Owner: M2.

- The token is 32 random bytes, base64url without padding (43 chars), sent only as the
  `andaaz_owner` cookie. The server stores and compares only its SHA-256 hex.
- `get_owner_hash`: a missing, malformed or unknown token is 401 `unauthorized`.
- `load_owned_job`: a malformed id, a missing job and another owner's job are all 404
  `not_found`, so job ids cannot be probed.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
from typing import Annotated

from fastapi import Depends, Request, Response

from backend.app.api.deps import get_job_repository, get_owner_limiter, get_owner_repository
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import Job
from backend.app.core.settings import Settings
from backend.app.repositories.jobs import DynamoJobRepository
from backend.app.repositories.owners import DynamoOwnerRepository
from backend.app.services.rate_limit import TokenBucket

COOKIE_NAME = "andaaz_owner"
COOKIE_PATH = "/api"
COOKIE_MAX_AGE_S = 31_536_000
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
JOB_ID_RE = re.compile(r"^job_[0-9a-z]{26}$")


def new_token() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_hash_from(request: Request) -> str | None:
    """The hash of the cookie token if it is well formed (not checked against storage)."""
    token = request.cookies.get(COOKIE_NAME)
    if token is None or not _TOKEN_RE.fullmatch(token):
        return None
    return hash_token(token)


def set_owner_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=COOKIE_MAX_AGE_S,
        path=COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
    )


def get_owner_hash(
    request: Request,
    owners: Annotated[DynamoOwnerRepository, Depends(get_owner_repository)],
    limiter: Annotated[TokenBucket, Depends(get_owner_limiter)],
) -> str:
    """The caller's owner hash. Also applies the per-owner request limit (API.md §1)."""
    owner_hash = token_hash_from(request)
    if owner_hash is None or not owners.exists(owner_hash):
        raise ApiError(ErrorCode.UNAUTHORIZED, "Your session is missing or has expired.")
    wait = limiter.take(owner_hash)
    if wait:
        raise ApiError(
            ErrorCode.RATE_LIMITED,
            "Too many requests. Slow down a little.",
            details={"retryAfterS": wait, "reason": "requests_per_minute"},
        )
    return owner_hash


def load_owned_job(
    job_id: str,
    owner_hash: Annotated[str, Depends(get_owner_hash)],
    repo: Annotated[DynamoJobRepository, Depends(get_job_repository)],
) -> Job:
    job = repo.get_for_owner(job_id, owner_hash) if JOB_ID_RE.fullmatch(job_id) else None
    if job is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Job not found.")
    return job


def client_ip(request: Request) -> str:
    """Caddy (the only ingress, see Caddyfile) appends the real peer to X-Forwarded-For and drops
    client-supplied values, so the right-most entry is trustworthy; direct hits use the socket."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        last = forwarded.split(",")[-1].strip()
        if last:
            return last
    return request.client.host if request.client else "unknown"
