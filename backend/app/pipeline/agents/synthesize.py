"""The ``synthesize`` stage body (docs/AI_PIPELINE.md §2.8): evidence bundle →
``recipe_draft.json``.

One model call writes a ``RecipeDraft`` that cites evidence IDs. Code then drops citations that do
not exist (each one recorded as an issue), puts ingredients and steps in the order of their
evidence, gives them ``i-`` and ``s-`` IDs, and turns the model's ``ref``s into those IDs. Times are
never taken from the model: they come from the cited evidence when the recipe is built. Whether a
claim is *supported* is decided in the next stage, not here.

A bundle without any evidence gives an empty draft and no model call; there is nothing a recipe
could rest on.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from backend.app.contracts.models import ValidationIssue
from backend.app.pipeline.agents.calls import ask
from backend.app.pipeline.agents.ports import ModelRefused, TextModel
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.config import PROMPT_VERSION
from backend.app.pipeline.context import CallBudget, StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import evidence_bundle_key, recipe_draft_key
from backend.app.pipeline.lexicon.loader import Lexicon, default_lexicon
from backend.app.pipeline.prompts import evidence_json, load_prompt
from backend.app.pipeline.schemas.draft import (
    NumberedDraft,
    NumberedIngredient,
    NumberedStep,
    RecipeDraft,
)
from backend.app.pipeline.speech.normalize_llm import speech_normalized_key
from backend.app.pipeline.validation.evidence import EvidenceIndex

ROLE = "agent"  # TextModel role → AGENT_MODEL_ID
DEFAULT_EFFORT = "high"  # MODEL_EFFORT_SYNTHESIS
FAILED = "Writing the recipe failed. You can retry."


class RecipeStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) the recipe stages use."""

    def exists(self, key: str) -> bool: ...
    def get_json(self, key: str) -> Any: ...
    def put_json(self, key: str, obj: Any) -> None: ...


def load_index(
    job_id: str, store: RecipeStore, lexicon: Lexicon, failed: str = FAILED
) -> EvidenceIndex:
    for key in (evidence_bundle_key(job_id), speech_normalized_key(job_id)):
        if not store.exists(key):
            raise StageError(
                "processing_failed", True, failed, log_detail=f"{key.rsplit('/', 1)[-1]} missing"
            )
    try:
        index = EvidenceIndex(
            store.get_json(evidence_bundle_key(job_id)),
            lexicon,
            store.get_json(speech_normalized_key(job_id))["items"],
        )
        for evidence_id in index.items:
            index.brief(evidence_id)  # every reference inside the bundle resolves
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise StageError(
            "processing_failed",
            True,
            failed,
            log_detail=f"malformed evidence ({type(exc).__name__})",
        ) from exc
    return index


def evidence_payload(index: EvidenceIndex) -> dict[str, Any]:
    named = sorted({food for i in index.items for food in index.names(i)})
    entries = [e for i in named if (e := index.lexicon.get(i)) is not None]
    return {
        "evidence": [index.brief(i) for i in sorted(index.items)],
        "events": [
            {
                "id": e["id"],
                "startS": e["startS"],
                "endS": e["endS"],
                "evidenceIds": e["evidenceIds"],
                "provenance": e["provenance"],
            }
            for e in index.events
        ],
        "lexicon": [
            {"lexiconId": e.id, "name": e.en, "typicalVagueUnits": list(e.typical_vague_units)}
            for e in entries
        ],
    }


def number_draft(job_id: str, draft: RecipeDraft, index: EvidenceIndex) -> NumberedDraft:
    """IDs, order and known citations, by code. Nothing is dropped here except citations of unknown
    evidence."""
    issues: list[ValidationIssue] = []

    def known(ids: Sequence[str], target: str) -> list[str]:
        unknown = sorted(set(ids) - set(index.items))
        if unknown:
            issues.append(
                ValidationIssue(
                    code="unknown_evidence_id",
                    target_ref=target,
                    resolved_by="removed",
                    message=f"The draft cited {len(unknown)} "
                    f"piece{'' if len(unknown) == 1 else 's'} of evidence that "
                    f"{'does' if len(unknown) == 1 else 'do'} not exist. Removed.",
                )
            )
        return index.known(ids)

    def when(ids: Sequence[str]) -> tuple[float, float]:
        good = index.known(ids)
        return index.span(good) if good else (float("inf"), float("inf"))

    ingredients, steps = [], []
    by_ref: dict[str, str] = {}
    for n, g in enumerate(
        sorted(draft.ingredients, key=lambda g: when(g.evidence_ids)[0]), start=1
    ):
        new_id = f"i-{n:02d}"
        by_ref.setdefault(g.ref, new_id)
        quantity = g.quantity.model_copy(
            update={"evidence_ids": known(g.quantity.evidence_ids, f"{new_id}.quantity")}
        )
        ingredients.append(
            NumberedIngredient.model_validate(
                {
                    **g.model_dump(),
                    "id": new_id,
                    "quantity": quantity.model_dump(),
                    "evidence_ids": known(g.evidence_ids, new_id),
                }
            )
        )
    for n, s in enumerate(sorted(draft.steps, key=lambda s: when(s.evidence_ids)), start=1):
        new_id = f"s-{n:02d}"
        points = [
            c.model_copy(
                update={"evidence_ids": known(c.evidence_ids, f"{new_id}.checkpoint[{i}]")}
            )
            for i, c in enumerate(s.visual_checkpoints)
        ]
        steps.append(
            NumberedStep.model_validate(
                {
                    **s.model_dump(),
                    "id": new_id,
                    "evidence_ids": known(s.evidence_ids, new_id),
                    "visual_checkpoints": [c.model_dump() for c in points],
                    "ingredient_ids": list(
                        dict.fromkeys(by_ref[r] for r in s.ingredient_refs if r in by_ref)
                    ),
                }
            )
        )
    return NumberedDraft(
        job_id=job_id,
        prompt_version=PROMPT_VERSION,
        title=draft.title,
        title_original=draft.title_original,
        description=draft.description,
        servings=draft.servings,
        servings_evidence_ids=index.known(draft.servings_evidence_ids),
        ingredients=ingredients,
        steps=steps,
        seeds=[s for s in draft.clarification_seeds if s.ingredient_ref in by_ref],
        issues=issues,
    )


def write_draft(
    job_id: str,
    index: EvidenceIndex,
    text_model: TextModel,
    budget: CallBudget,
    effort: str,
    *,
    previous: Mapping[str, Any] | None = None,
    problems: Sequence[Mapping[str, Any]] = (),
    answers: SavedAnswers | None = None,
) -> NumberedDraft | None:
    """One synthesis call, or the one repair call when ``previous`` is given. None when the budget
    allows no call."""
    payload = evidence_payload(index)
    if previous is not None:
        payload |= {"previousDraft": previous, "problems": list(problems)}
    system, user = load_prompt("synthesize" if previous is None else "repair").render(
        evidence=evidence_json(payload)
    )
    draft = ask(
        text_model,
        budget,
        role=ROLE,
        system=system,
        user=user,
        schema=RecipeDraft,
        effort=effort,
        failed=FAILED,
        answers=answers,
    )
    return None if draft is None else number_draft(job_id, draft, index)


def synthesize_job_recipe(
    job_id: str,
    *,
    store: RecipeStore,
    text_model: TextModel,
    budget: CallBudget,
    lexicon: Lexicon | None = None,
    effort: str = DEFAULT_EFFORT,
    answers: SavedAnswers | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """Run ``synthesize`` for one job. Idempotent: an existing ``recipe_draft.json`` is returned
    without a call."""
    key = recipe_draft_key(job_id)
    if store.exists(key):
        done = store.get_json(key)
        return StageOutcome(
            [key],
            "The recipe was already drafted.",
            {
                "reused": 1.0,
                "ingredients": float(len(done["ingredients"])),
                "steps": float(len(done["steps"])),
            },
        )
    started = clock()
    index = load_index(job_id, store, lexicon or default_lexicon())
    if cancelled():
        raise StageCancelled()
    used = budget.used("llm")
    answers = answers or SavedAnswers(store, job_id)
    if index.items:
        try:
            draft = write_draft(job_id, index, text_model, budget, effort, answers=answers)
        except ModelRefused as exc:
            raise StageError(
                "processing_failed",
                False,
                "We could not write a recipe for this video.",
                log_detail="synthesize: refused",
            ) from exc
        if draft is None:
            raise StageError(
                "processing_failed", True, FAILED, log_detail="synthesize: call budget exhausted"
            )
    else:
        draft = NumberedDraft(
            job_id=job_id,
            prompt_version=PROMPT_VERSION,
            title="",
            title_original=None,
            description=None,
            servings=None,
            servings_evidence_ids=[],
            ingredients=[],
            steps=[],
            seeds=[],
            issues=[],
        )
    store.put_json(key, draft.wire())
    n_i, n_s = len(draft.ingredients), len(draft.steps)
    return StageOutcome(
        [key],
        f"Recipe drafted: {n_i} ingredient{'' if n_i == 1 else 's'}, {n_s} "
        f"step{'' if n_s == 1 else 's'}.",
        {
            "ingredients": float(n_i),
            "steps": float(n_s),
            "calls": float(budget.used("llm") - used),
            "unknown_citations": float(len(draft.issues)),
            "evidence_items": float(len(index.items)),
            **answers.metrics(),
            "latency_s": round(clock() - started, 3),
        },
    )
