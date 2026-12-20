"""Recipe routes: read, versions, answers, export (API.md §2.9-§2.12). Owner: M2."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from backend.app.api.deps import get_recipe_service
from backend.app.auth.owner import load_owned_job
from backend.app.contracts.enums import ExportFormat
from backend.app.contracts.models import (
    AnswersRequest,
    ContractModel,
    ErrorResponse,
    Evidence,
    Job,
    Recipe,
    RecipeResponse,
    RecipeVersionSummary,
)
from backend.app.services.recipes import RecipeService

router = APIRouter(prefix="/jobs/{job_id}", tags=["recipes"])

Service = Annotated[RecipeService, Depends(get_recipe_service)]
OwnedJob = Annotated[Job, Depends(load_owned_job)]


class RecipeVersionList(ContractModel):
    """API-only: GET /recipe/versions, newest first."""

    items: list[RecipeVersionSummary]


class AnswersResponse(ContractModel):
    """API-only: PATCH /answers returns the new version, its evidence and the job."""

    recipe: Recipe
    evidence: list[Evidence]
    job: Job


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {c: {"model": ErrorResponse} for c in codes}


@router.get(
    "/recipe",
    response_model=RecipeResponse,
    summary="The current (or a given) recipe version with the evidence it cites",
    responses=_errors(400, 401, 404, 409),
)
def get_recipe(
    job: OwnedJob,
    svc: Service,
    version: Annotated[int | None, Query(ge=1, le=99_999)] = None,
) -> RecipeResponse:
    view = svc.get(job, version)
    return RecipeResponse(recipe=view.recipe, evidence=view.evidence)


@router.get(
    "/recipe/versions",
    response_model=RecipeVersionList,
    summary="Every recipe version, newest first",
    responses=_errors(401, 404, 409),
)
def list_versions(job: OwnedJob, svc: Service) -> RecipeVersionList:
    return RecipeVersionList(items=svc.versions(job))


@router.patch(
    "/answers",
    response_model=AnswersResponse,
    summary="Answer clarifications and/or edit the recipe; creates the next version",
    responses=_errors(400, 401, 403, 404, 409, 422),
)
def patch_answers(job: OwnedJob, body: AnswersRequest, svc: Service) -> AnswersResponse:
    view, fresh = svc.answer(job, body)
    return AnswersResponse(recipe=view.recipe, evidence=view.evidence, job=fresh)


@router.get(
    "/export",
    summary="Download the recipe as JSON or Markdown",
    response_class=Response,
    responses={
        200: {
            "content": {"application/json": {}, "text/markdown": {}},
            "description": "The export file (attachment)",
        },
        **_errors(400, 401, 404, 409, 500),
    },
)
def export_recipe(
    job: OwnedJob,
    svc: Service,
    format: Annotated[ExportFormat, Query()] = ExportFormat.JSON,  # noqa: A002 - API name
    version: Annotated[int | None, Query(ge=1, le=99_999)] = None,
) -> Response:
    file = svc.export(job, format, version)
    return Response(
        file.content,
        media_type=file.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file.filename}"',
            "Cache-Control": "no-store",
        },
    )
