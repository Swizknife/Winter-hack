"""Recipes: read, list versions, apply answers/edits, export (API.md §2.9-§2.12). Owner: M2."""

from __future__ import annotations

import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from backend.app.contracts.enums import ClarificationStatus, ExportFormat, JobStatus
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import (
    AnswersRequest,
    Evidence,
    EvidenceBundle,
    Job,
    Recipe,
    RecipeVersionSummary,
)
from backend.app.contracts.ports import ObjectStore
from backend.app.contracts.state_machine import InvalidStateTransition
from backend.app.core.logging import get_logger
from backend.app.export.json_export import export_json
from backend.app.export.markdown_export import export_markdown
from backend.app.repositories.jobs import DynamoJobRepository, now_iso
from backend.app.services.answers import AnswerApplier
from backend.app.services.evidence import load_bundle, referenced_evidence_ids
from backend.app.services.recipe_invariants import check_recipe

log = get_logger("andaaz.recipes")

EDITABLE = frozenset({JobStatus.NEEDS_REVIEW, JobStatus.READY})


def _not_ready() -> ApiError:
    return ApiError(ErrorCode.INVALID_STATE_TRANSITION, "Recipe not ready.")


MEDIA_TYPES = {
    ExportFormat.JSON: "application/json; charset=utf-8",
    ExportFormat.MD: "text/markdown; charset=utf-8",
}


def slugify(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")[:60].strip("-")
    return slug or "recipe"


@dataclass(frozen=True)
class ExportFile:
    content: bytes
    filename: str
    media_type: str


@dataclass(frozen=True)
class RecipeView:
    recipe: Recipe
    evidence: list[Evidence]


class RecipeService:
    def __init__(self, *, jobs: DynamoJobRepository, store: ObjectStore) -> None:
        self._jobs = jobs
        self._store = store

    def _evidence(self, recipe: Recipe, bundle: EvidenceBundle | None) -> list[Evidence]:
        if bundle is None:
            log.warning("evidence bundle missing", extra={"job_id": recipe.job_id})
            return []
        wanted = referenced_evidence_ids(recipe)
        return [e for e in bundle.evidence if e.id in wanted]

    # ------------------------------------------------------------------ GET /recipe
    def get(self, job: Job, version: int | None) -> RecipeView:
        if job.current_recipe_version is None:
            raise _not_ready()
        recipe = self._jobs.get_recipe(job.id, version)
        if recipe is None:
            raise ApiError(ErrorCode.NOT_FOUND, "That recipe version doesn't exist.")
        return RecipeView(recipe, self._evidence(recipe, load_bundle(self._store, job.id)))

    # ------------------------------------------------------------------ GET /recipe/versions
    def versions(self, job: Job) -> list[RecipeVersionSummary]:
        if job.current_recipe_version is None:
            raise _not_ready()
        return sorted(self._jobs.list_recipe_versions(job.id), key=lambda v: -v.version)

    # ------------------------------------------------------------------ PATCH /answers
    def answer(self, job: Job, req: AnswersRequest) -> tuple[RecipeView, Job]:
        if job.current_recipe_version is None or job.status not in EDITABLE:
            raise _not_ready()
        if req.expected_version != job.current_recipe_version:
            raise ApiError(
                ErrorCode.VERSION_CONFLICT,
                "This recipe was changed elsewhere. Reload and try again.",
                details={"currentVersion": job.current_recipe_version},
            )
        current = self._jobs.get_recipe(job.id, job.current_recipe_version)
        if current is None:
            raise _not_ready()
        bundle = load_bundle(self._store, job.id)

        if req.answers or req.edits:
            applier = AnswerApplier(current, bundle, now_iso())
            new = applier.apply(req).recipe
            issues = check_recipe(
                new, bundle, job.media.duration_s, check_start_order=not applier.reordered
            )
            if issues:
                raise ApiError(
                    ErrorCode.INVALID_REQUEST,
                    "These changes would make the recipe inconsistent.",
                    details={"issues": [i.as_dict() for i in issues]},
                    status=422,
                )
            self._jobs.put_recipe_version(new, expected_current=req.expected_version)
            log.info("recipe version written", extra={"job_id": job.id, "version": new.version})
        elif not req.finalize:
            raise ApiError(ErrorCode.INVALID_REQUEST, "Nothing to change.")
        else:
            new = current

        blocking_open = any(
            c.blocking and c.status is ClarificationStatus.OPEN for c in new.clarifications
        )
        if job.status is JobStatus.NEEDS_REVIEW and (req.finalize or not blocking_open):
            try:
                self._jobs.transition(job.id, JobStatus.NEEDS_REVIEW, JobStatus.READY)
            except InvalidStateTransition:
                pass  # finalized concurrently or cancelled; the fresh job below tells the client
        fresh = self._jobs.get(job.id)
        if fresh is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Job not found.")
        return RecipeView(new, self._evidence(new, bundle)), fresh

    # ------------------------------------------------------------------ GET /export
    def export(self, job: Job, fmt: ExportFormat, version: int | None) -> ExportFile:
        view = self.get(job, version)
        recipe = view.recipe
        try:
            if fmt is ExportFormat.JSON:
                content = export_json(recipe, view.evidence)
            else:
                content = export_markdown(recipe)
            key = f"jobs/{job.id}/exports/recipe_v{recipe.version}.{fmt.value}"
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"export.{fmt.value}"
                path.write_bytes(content)
                self._store.put_file(key, path, MEDIA_TYPES[fmt].split(";")[0])
        except Exception as exc:
            log.warning("export failed", extra={"job_id": job.id, "exc_type": type(exc).__name__})
            raise ApiError(
                ErrorCode.EXPORT_FAILED,
                "The export couldn't be created. Try again.",
                retryable=True,
            ) from None
        return ExportFile(
            content, f"{slugify(recipe.title)}-v{recipe.version}.{fmt.value}", MEDIA_TYPES[fmt]
        )
