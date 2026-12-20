"""POST /api/v1/sessions (API.md §2.1). Owner: M2."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from backend.app.api.deps import get_owner_repository, get_session_limiter, get_settings
from backend.app.auth.owner import (
    client_ip,
    hash_token,
    new_token,
    set_owner_cookie,
    token_hash_from,
)
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import ContractModel, ErrorResponse
from backend.app.core.settings import Settings
from backend.app.repositories.owners import DynamoOwnerRepository
from backend.app.services.rate_limit import TokenBucket

router = APIRouter(tags=["sessions"])


class SessionResponse(ContractModel):
    """API-only response (not shared with the pipeline or worker)."""

    owner_created: bool


@router.post(
    "/sessions",
    response_model=SessionResponse,
    summary="Create or reuse the anonymous owner session",
    responses={
        403: {"model": ErrorResponse, "description": "Missing or foreign Origin"},
        429: {"model": ErrorResponse, "description": "Too many new sessions from this address"},
    },
)
def create_session(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    owners: Annotated[DynamoOwnerRepository, Depends(get_owner_repository)],
    limiter: Annotated[TokenBucket, Depends(get_session_limiter)],
) -> SessionResponse:
    current = token_hash_from(request)
    if current is not None and owners.exists(current):
        return SessionResponse(owner_created=False)  # idempotent: the token is not rotated

    wait = limiter.take(client_ip(request))
    if wait:
        raise ApiError(
            ErrorCode.RATE_LIMITED,
            "Too many new sessions. Try again shortly.",
            details={"retryAfterS": wait},
        )
    token = new_token()
    if not owners.create(hash_token(token)):  # 2^-256 collision: never silently share an owner
        raise ApiError(ErrorCode.INTERNAL_ERROR, "Could not create a session.", retryable=True)
    set_owner_cookie(response, token, settings)
    return SessionResponse(owner_created=True)
