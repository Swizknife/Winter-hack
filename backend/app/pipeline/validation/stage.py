"""The ``validate`` stage body (docs/AI_PIPELINE.md §2.9): draft → rules → blind verifier →
questions → Recipe v1.

1. The rules and the verifier check the draft. When more than ``REPAIR_THRESHOLD`` of its claims
   were removed, weakened or rewritten, the model gets one chance to write it again, knowing the
   problems. The second draft goes through the
   same checks. There is no third.
2. Code builds the recipe: provenance from each item's own evidence, times from the evidence, notes
   and questions.
3. ``metrics.json``, then ``validation.json`` (which holds the finished recipe), then the
   repository. A retry that finds ``validation.json`` only stores that recipe, so no model call is
   ever paid for twice. Version 1 is written once: a recipe that already exists, perhaps edited by
   the user, is left alone.

``metrics["needs_review"]`` is the final-status hint for the runner (INTEGRATION_CONTRACT §8.2 rule
4).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from backend.app.contracts.enums import Provenance, QtyStatus, RecipeAuthor, ValidationStatus
from backend.app.contracts.models import (
    Clarification,
    Ingredient,
    Recipe,
    RecipeStep,
    RecipeValidation,
    ValidationIssue,
)
from backend.app.pipeline.agents.ports import ModelRefused, TextModel
from backend.app.pipeline.agents.synthesize import DEFAULT_EFFORT as SYNTHESIS_EFFORT
from backend.app.pipeline.agents.synthesize import RecipeStore, load_index, write_draft
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.config import PROMPT_VERSION, REPAIR_THRESHOLD
from backend.app.pipeline.context import CallBudget, StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import (
    frames_coarse_key,
    metrics_key,
    recipe_draft_key,
    validation_key,
    vision_windows_key,
)
from backend.app.pipeline.lexicon.loader import Lexicon, default_lexicon
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.schemas.draft import NumberedDraft
from backend.app.pipeline.schemas.verdicts import ClaimVerdict
from backend.app.pipeline.validation.clarify import build_clarifications, mmss
from backend.app.pipeline.validation.evidence import EvidenceIndex
from backend.app.pipeline.validation.ports import RecipeRepository
from backend.app.pipeline.validation.rules import apply_rules
from backend.app.pipeline.validation.verifier import DEFAULT_EFFORT as VERIFIER_EFFORT
from backend.app.pipeline.validation.verifier import Claim, apply_verdicts, claims_in, verify
from backend.app.pipeline.validation.work import Work, WorkIngredient

VALIDATOR_VERSION = f"validator-1.0+prompts-{PROMPT_VERSION}"
FAILED = "Checking the recipe failed. You can retry."
Round = tuple[Work, list[Claim], dict[str, ClaimVerdict]]


def _utc_now() -> datetime:
    return datetime.now(UTC)


# --- building the recipe -------------------------------------------------------------------------


def _provenance(ids: list[str], index: EvidenceIndex) -> Provenance:
    said, shown = bool(index.speech(ids)), bool(index.visual(ids))
    if said:
        return Provenance.SPOKEN_AND_VISUAL if shown else Provenance.SPOKEN
    return Provenance.VISUAL


def _notes(item: WorkIngredient, index: EvidenceIndex) -> str | None:
    if not index.speech(item.evidence_ids):
        return f"Seen at {mmss(index.span(item.evidence_ids)[0])}. The cook did not mention it."
    if item.quantity.status == "unknown":
        return "The amount was not said or shown."
    if item.quantity.vague_unit == "spoonful" and item.ask_amount:
        return "Spoon size not confirmed."
    return None


def _issues(work: Work, clarifications: list[Clarification]) -> list[ValidationIssue]:
    """An issue that led to a question names it ("… and asked the cook (c-01).")."""
    asked: dict[str, str] = {}
    for c in clarifications:
        asked.setdefault(c.target.id, c.id)
    out = []
    for i in work.issues:
        message, resolved = i.message, i.resolved_by
        if i.asked is not None:
            cid = asked.get(i.asked)
            message += f" and asked the cook ({cid})." if cid else "."
            resolved = "clarification" if cid else "downgraded"
        out.append(
            ValidationIssue(
                code=i.code, target_ref=i.target_ref, message=message, resolved_by=resolved
            )
        )
    return out


def _steps(work: Work, index: EvidenceIndex) -> list[RecipeStep]:
    out: list[RecipeStep] = []
    for s in sorted(work.steps, key=lambda s: (*index.span(s.evidence_ids), s.id)):
        start, end = index.span(s.evidence_ids)
        spoken = sorted(
            (index.utterance_of(i) for i in index.speech(s.evidence_ids)),
            key=lambda u: (u["startS"], u["id"]),
        )
        out.append(
            RecipeStep(
                id=s.id,
                order=len(out) + 1,
                instruction_en=s.instruction_en,
                instruction_original=s.instruction_original,
                source_utterance_ids=[u["id"] for u in spoken],
                evidence_ids=s.evidence_ids,
                start_s=round(start, 3),
                end_s=round(end, 3),
                provenance=_provenance(s.evidence_ids, index),
                visual_checkpoints=list(s.checkpoints.values()),
                ingredient_ids=s.ingredient_ids,
                stated_duration=s.stated_duration,
            )
        )
    return out


def build_recipe(
    job_id: str,
    work: Work,
    clarifications: list[Clarification],
    index: EvidenceIndex,
    created_at: str,
) -> Recipe:
    ingredients = [
        Ingredient(
            id=i.id,
            name=i.name,
            name_original=i.name_original,
            lexicon_id=i.lexicon_id,
            quantity=i.quantity,
            evidence_ids=i.evidence_ids,
            provenance=_provenance(i.evidence_ids, index),
            notes=_notes(i, index),
        )
        for i in work.ingredients
    ]
    steps = _steps(work, index)
    blocking = any(c.blocking for c in clarifications)
    status = ValidationStatus.NEEDS_REVIEW if blocking else ValidationStatus.PASSED
    if not steps or not ingredients:
        status = ValidationStatus.FAILED
    return Recipe(
        recipe_id="rcp_" + job_id.removeprefix("job_"),
        job_id=job_id,
        version=1,
        parent_version=None,
        title=work.title,
        title_original=work.title_original,
        description=work.description,
        servings=work.servings,
        ingredients=ingredients,
        steps=steps,
        clarifications=clarifications,
        validation=RecipeValidation(
            status=status,
            issues=_issues(work, clarifications),
            validator_version=VALIDATOR_VERSION,
        ),
        created_by=RecipeAuthor.PIPELINE,
        change_summary=None,
        created_at=created_at,
    )


# --- the stage -----------------------------------------------------------------------------------


def _outcome(recipe: Recipe, keys: list[str], metrics: dict[str, float]) -> StageOutcome:
    n = sum(c.status == "open" for c in recipe.clarifications)
    if recipe.validation.status == "failed":
        detail = "We could not find a complete recipe in this video. Please review it."
    elif n:
        detail = f"Recipe ready, with {n} question{'' if n == 1 else 's'} for you."
    else:
        detail = "Recipe ready."
    return StageOutcome(
        keys, detail, {**metrics, "needs_review": float(recipe.validation.status != "passed")}
    )


def _claim_record(claim: Claim, verdict: ClaimVerdict | None) -> dict[str, Any]:
    return {
        "claimRef": claim.ref,
        "claim": claim.text,
        "evidenceIds": claim.evidence_ids,
        "verdict": verdict.verdict if verdict else "unverified",
        "rationale": verdict.rationale if verdict else None,
        "citedEvidenceIds": verdict.cited_evidence_ids if verdict else [],
    }


def _metrics(
    recipe: Recipe, checked: Round, share: float, tried: bool, kept: bool
) -> dict[str, float]:
    work, claims, verdicts = checked
    kinds = [v.verdict for v in verdicts.values()]
    resolved = [i.resolved_by for i in recipe.validation.issues]
    quantities = [i.quantity.status for i in recipe.ingredients]
    return {
        "ingredients": float(len(recipe.ingredients)),
        "steps": float(len(recipe.steps)),
        "claims": float(len(claims)),
        "claims_supported": float(kinds.count("supported")),
        "claims_insufficient": float(kinds.count("insufficient")),
        "claims_contradicted": float(kinds.count("contradicted")),
        "claims_unverified": float(len(work.unverified)),
        "affected_share": round(share, 4),
        "repair_rounds": float(tried),
        "repair_kept": float(kept),
        "issues": float(len(resolved)),
        "removed": float(resolved.count("removed")),
        "downgraded": float(resolved.count("downgraded")),
        "repaired": float(resolved.count("repaired")),
        "exact_refused": float(
            sum(i.code == "unsupported_exact_quantity" for i in recipe.validation.issues)
        ),
        "quantities_observed": float(quantities.count(QtyStatus.OBSERVED)),
        "quantities_estimated": float(quantities.count(QtyStatus.ESTIMATED)),
        "quantities_unknown": float(quantities.count(QtyStatus.UNKNOWN)),
        "clarifications": float(len(recipe.clarifications)),
        "clarifications_blocking": float(sum(c.blocking for c in recipe.clarifications)),
    }


def validate_job_recipe(
    job_id: str,
    *,
    store: RecipeStore,
    repository: RecipeRepository,
    text_model: TextModel,
    budget: CallBudget,
    lexicon: Lexicon | None = None,
    verifier_effort: str = VERIFIER_EFFORT,
    synthesis_effort: str = SYNTHESIS_EFFORT,
    repair_threshold: float = REPAIR_THRESHOLD,
    escalate: bool = False,
    stage_metrics: Mapping[str, Mapping[str, float]] | None = None,
    answers: SavedAnswers | None = None,
    usage: Callable[[], Mapping[str, float]] = dict,
    now: Callable[[], datetime] = _utc_now,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """Run ``validate`` for one job. ``stage_metrics`` (stage → metrics) of the earlier stages go
    into metrics.json, and so do this stage's own, with what ``usage`` says its calls used."""
    keys = [validation_key(job_id), metrics_key(job_id)]
    if store.exists(validation_key(job_id)):
        done = Recipe.model_validate(store.get_json(validation_key(job_id))["recipe"])
        if repository.get_recipe(job_id, 1) is None:
            repository.put_recipe_version(done, expected_current=None)
        return _outcome(done, keys, {"reused": 1.0})
    if not store.exists(recipe_draft_key(job_id)):
        raise StageError(
            "processing_failed", True, FAILED, log_detail="validate: recipe_draft.json missing"
        )
    started, used = clock(), budget.used("llm")
    answers = answers or SavedAnswers(store, job_id)
    index = load_index(job_id, store, lexicon or default_lexicon(), FAILED)
    draft = NumberedDraft.model_validate(store.get_json(recipe_draft_key(job_id)))
    windows = (
        store.get_json(vision_windows_key(job_id))["windows"]
        if store.exists(vision_windows_key(job_id))
        else []
    )
    coarse = frames_coarse_key(job_id)
    duration = float(store.get_json(coarse)["durationS"]) if store.exists(coarse) else None

    def check(d: NumberedDraft) -> Round:
        if cancelled():
            raise StageCancelled()
        work = apply_rules(d, index, duration)
        claims = claims_in(work)
        verdicts = (
            verify(
                claims,
                index,
                text_model,
                budget,
                effort=verifier_effort,
                failed=FAILED,
                escalate=escalate,
                answers=answers,
                cancelled=cancelled,
            )
            if claims
            else {}
        )
        apply_verdicts(work, claims, verdicts, index)
        return work, claims, verdicts

    final, final_draft = check(draft), draft
    share = final[0].affected_share()
    tried, kept = share > repair_threshold, False
    if tried:
        if cancelled():
            raise StageCancelled()
        problems = [
            {"code": i.code, "target": i.target_ref, "message": i.message} for i in final[0].issues
        ]
        try:
            second_draft = write_draft(
                job_id,
                index,
                text_model,
                budget,
                synthesis_effort,
                previous=draft.wire(),
                problems=problems,
                answers=answers,
            )
            second = check(second_draft) if second_draft is not None else None
        except StageCancelled:
            raise
        except (ModelRefused, StageError):
            second = None  # the first recipe is already safe to keep
        if (
            second is not None
            and second_draft is not None
            and second[0].surviving() >= final[0].surviving()
        ):
            final, final_draft, kept = second, second_draft, True

    work, claims, verdicts = final
    ids = {i.ref: i.id for i in reversed(final_draft.ingredients)}
    clarifications = build_clarifications(
        work,
        index,
        windows,
        [(ids[s.ingredient_ref], s.kind) for s in final_draft.seeds if s.ingredient_ref in ids],
    )
    recipe = build_recipe(
        job_id,
        work,
        clarifications,
        index,
        now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    metrics = {
        **_metrics(recipe, final, share, tried, kept),
        "calls": float(budget.used("llm") - used),
        **answers.metrics(),
        **usage(),
        "latency_s": round(clock() - started, 3),
    }
    if cancelled():
        raise StageCancelled()
    store.put_json(
        metrics_key(job_id),
        {
            "jobId": job_id,
            "promptVersion": PROMPT_VERSION,
            "validatorVersion": VALIDATOR_VERSION,
            "stages": {
                **{k: dict(v) for k, v in (stage_metrics or {}).items()},
                "validate": metrics,
            },
        },
    )
    store.put_json(
        validation_key(job_id),
        {
            "jobId": job_id,
            "validatorVersion": VALIDATOR_VERSION,
            "repaired": kept,
            "claims": [_claim_record(c, verdicts.get(c.ref)) for c in claims],
            "recipe": wire(recipe),
        },
    )
    if repository.get_recipe(job_id, 1) is None:
        repository.put_recipe_version(recipe, expected_current=None)
    return _outcome(recipe, keys, metrics)
