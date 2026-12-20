"""``RecipeDraft`` (docs/MODEL_STRATEGY.md §3.3): what the synthesis model returns, and the numbered
draft that
``synthesize`` stores in ``recipe_draft.json``.

The model writes no IDs and no times. It links a step to an ingredient with a short ``ref`` of its
own, cites evidence IDs it was given, and cannot say ``confirmed``. A draft quantity is loose on
purpose: "1 tbsp, estimated" is valid here and is downgraded by validation/rules.py, instead of
making the whole answer invalid. Nothing here reaches the user
before those rules.
"""

from __future__ import annotations

from typing import Literal

from backend.app.contracts.enums import StandardUnit
from backend.app.contracts.models import ValidationIssue
from backend.app.pipeline.schemas.base import SchemaModel

# --- what the model returns ----------------------------------------------------------------------


class DraftQuantity(SchemaModel):
    amount: float | None
    unit: StandardUnit | None
    vague_unit: str | None
    descriptor_original: str | None
    status: Literal["observed", "estimated", "unknown"]
    evidence_ids: list[str]


class DraftIngredient(SchemaModel):
    ref: str  # the model's own short name for it, used by steps and seeds
    name: str
    name_original: str | None
    lexicon_id: str | None
    quantity: DraftQuantity
    evidence_ids: list[str]


class DraftCheckpoint(SchemaModel):
    description: str
    frame_id: str
    evidence_ids: list[str]


class DraftStep(SchemaModel):
    instruction_en: str
    instruction_original: str | None
    evidence_ids: list[str]
    ingredient_refs: list[str]
    stated_duration: str | None
    visual_checkpoints: list[DraftCheckpoint]


class ClarificationSeed(SchemaModel):
    """Something the model thinks is worth asking. Code decides, and code writes the question."""

    ingredient_ref: str
    kind: Literal["quantity", "ingredient_identity"]


class RecipeDraft(SchemaModel):
    title: str
    title_original: str | None
    description: str | None
    servings: str | None
    servings_evidence_ids: list[str]
    ingredients: list[DraftIngredient]
    steps: list[DraftStep]
    clarification_seeds: list[ClarificationSeed]


# --- what synthesize stores ----------------------------------------------------------------------


class NumberedIngredient(DraftIngredient):
    id: str  # i-03


class NumberedStep(DraftStep):
    id: str  # s-02
    ingredient_ids: list[str]


class NumberedDraft(SchemaModel):
    job_id: str
    prompt_version: str
    title: str
    title_original: str | None
    description: str | None
    servings: str | None
    servings_evidence_ids: list[str]
    ingredients: list[NumberedIngredient]
    steps: list[NumberedStep]
    seeds: list[ClarificationSeed]
    issues: list[ValidationIssue]  # citations that code dropped
