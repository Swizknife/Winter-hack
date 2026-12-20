"""Jobs routes: create, start, list, get, media, retry, cancel, delete (API.md §2). Owner: M2."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse

from backend.app.api.deps import get_deletion_service, get_job_service
from backend.app.auth.owner import get_owner_hash, load_owned_job
from backend.app.contracts.models import (
    CreateJobRequest,
    CreateJobResponse,
    ErrorResponse,
    Job,
    JobList,
    MediaUrls,
)
from backend.app.services.deletion import DeletionService
from backend.app.services.jobs import JobService

router = APIRouter(prefix="/jobs", tags=["jobs"])

Service = Annotated[JobService, Depends(get_job_service)]
Owner = Annotated[str, Depends(get_owner_hash)]
OwnedJob = Annotated[Job, Depends(load_owned_job)]


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {c: {"model": ErrorResponse} for c in codes}


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CreateJobResponse,
    summary="Create a job and get a presigned upload URL",
    responses=_errors(400, 401, 403, 413, 429),
)
def create_job(body: CreateJobRequest, owner: Owner, svc: Service) -> CreateJobResponse:
    return svc.create(body, owner)


@router.post(
    "/{job_id}/start",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Job,
    summary="Validate the upload and enqueue processing once (idempotent)",
    responses={
        200: {"model": Job, "description": "Already started: the current job"},
        **_errors(401, 403, 404, 409, 410, 413, 422, 503),
    },
)
def start_job(job: OwnedJob, svc: Service) -> Any:
    result = svc.start(job)
    body = result.job.model_dump(by_alias=True, mode="json")
    return JSONResponse(body, status_code=202 if result.started else 200)


@router.get(
    "",
    response_model=JobList,
    summary="List my jobs, newest first",
    responses=_errors(400, 401),
)
def list_jobs(
    owner: Owner,
    svc: Service,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
) -> JobList:
    return svc.list(owner, limit, cursor)


@router.get(
    "/{job_id}",
    response_model=Job,
    summary="Get one job (poll while active)",
    responses=_errors(401, 404),
)
def get_job(job: OwnedJob, response: Response) -> Job:
    response.headers["Cache-Control"] = "no-store"
    return job


@router.get(
    "/{job_id}/media",
    response_model=MediaUrls,
    summary="Short-lived playback URLs for the video and the frames the recipe shows",
    responses=_errors(401, 404),
)
def get_media(job: OwnedJob, svc: Service, response: Response) -> MediaUrls:
    response.headers["Cache-Control"] = "no-store"
    return svc.media(job)


@router.post(
    "/{job_id}/retry",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Job,
    summary="Retry a failed job (when its error is retryable and attempts remain)",
    responses=_errors(401, 403, 404, 409, 503),
)
def retry_job(job: OwnedJob, svc: Service) -> Job:
    return svc.retry(job)


@router.post(
    "/{job_id}/cancel",
    response_model=Job,
    summary="Cancel a job that is not finished",
    responses=_errors(401, 403, 404, 409),
)
def cancel_job(job: OwnedJob, svc: Service) -> Job:
    return svc.cancel(job)


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the job and everything derived from it",
    response_class=Response,
    responses=_errors(401, 403, 404, 503),
)
def delete_job(
    job: OwnedJob, deleter: Annotated[DeletionService, Depends(get_deletion_service)]
) -> Response:
    deleter.delete(job)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
