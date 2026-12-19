"""The contract's recipe models (INTEGRATION_CONTRACT §5.4, §5.5), with their invariants.

M2 owns these shapes. Until ``backend/app/contracts`` exists the pipeline builds Recipe v1 with this copy, which gives
the same camelCase JSON. ``Quantity`` refuses what must never exist, such as an estimated quantity in tablespoons.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.pipeline.schemas.alignment import Provenance
from app.pipeline.schemas.base import SchemaModel

StandardUnit = Literal["g", "kg", "ml", "l", "tsp", "tbsp", "cup", "piece"]
QtyStatus = Literal["observed", "estimated", "confirmed", "unknown"]
ClarificationKind = Literal["quantity", "ingredient_identity", "visual_observation", "missing_info"]
IssueCode = Literal[
    "unknown_evidence_id",
    "unsupported_exact_quantity",
    "timestamp_out_of_range",
    "step_order",
    "contradiction",
    "unsupported_claim",
    "missing_evidence",
]
ResolvedBy = Literal["downgraded", "removed", "clarification", "repaired"]


class Quantity(SchemaModel):
    amount: float | None = Field(default=None, gt=0)
    unit: StandardUnit | None = None
    vague_unit: str | None = None
    descriptor_original: str | None = None
    status: QtyStatus
    evidence_ids: list[str] = []
    clarification_id: str | None = None

    @model_validator(mode="after")
    def _invariant(self) -> Quantity:
        if self.unit is not None and self.vague_unit is not None:
            raise ValueError("unit and vague_unit are mutually exclusive")
        if self.status == "observed" and (self.amount is None or self.unit is None or not self.evidence_ids):
            raise ValueError("observed requires amount, unit and evidence_ids")
        if self.status == "estimated" and self.unit is not None:
            raise ValueError("estimated quantities cannot use a standard unit")
        if self.status == "estimated" and self.vague_unit is None and self.descriptor_original is None:
            raise ValueError("estimated requires vague_unit or descriptor_original")
        if self.status == "confirmed" and self.clarification_id is None:
            raise ValueError("confirmed requires clarification_id")
        if self.status == "unknown" and (self.amount is not None or self.unit is not None):
            raise ValueError("unknown cannot carry amount or unit")
        return self


class VisualCheckpoint(SchemaModel):
    description: str
    frame_id: str
    t_s: float
    evidence_ids: list[str] = Field(min_length=1)


class Ingredient(SchemaModel):
    id: str
    name: str
    name_original: str | None
    lexicon_id: str | None
    quantity: Quantity
    evidence_ids: list[str]
    provenance: Provenance
    notes: str | None


class RecipeStep(SchemaModel):
    id: str
    order: int = Field(ge=1)
    instruction_en: str
    instruction_original: str | None
    source_utterance_ids: list[str]
    evidence_ids: list[str]
    start_s: float
    end_s: float
    provenance: Provenance
    visual_checkpoints: list[VisualCheckpoint] = []
    ingredient_ids: list[str] = []
    stated_duration: str | None


class ClarificationOption(SchemaModel):
    id: str
    label: str
    quantity: Quantity | None


class ClarificationTarget(SchemaModel):
    type: Literal["ingredient", "step", "observation"]
    id: str
    field: str


class ClarificationAnswer(SchemaModel):
    choice: Literal["option", "custom", "keep_approximate", "unknown", "correct_text", "confirm"]
    option_id: str | None
    custom_quantity: Quantity | None
    text: str | None
    answered_at: str


class Clarification(SchemaModel):
    id: str
    kind: ClarificationKind
    target: ClarificationTarget
    question: str
    at_s: float
    evidence_ids: list[str] = Field(min_length=1)
    options: list[ClarificationOption]
    allow_custom: bool
    allow_keep_approximate: bool
    allow_unknown: bool
    blocking: bool
    status: Literal["open", "answered", "dismissed"]
    answer: ClarificationAnswer | None


class ValidationIssue(SchemaModel):
    code: IssueCode
    target_ref: str
    message: str
    resolved_by: ResolvedBy | None


class RecipeValidation(SchemaModel):
    status: Literal["passed", "needs_review", "failed"]
    issues: list[ValidationIssue]
    validator_version: str


class Recipe(SchemaModel):
    recipe_id: str
    job_id: str
    version: int = Field(ge=1)
    parent_version: int | None
    title: str
    title_original: str | None
    description: str | None
    servings: str | None
    ingredients: list[Ingredient]
    steps: list[RecipeStep]
    clarifications: list[Clarification]
    validation: RecipeValidation
    created_by: Literal["pipeline", "user"]
    change_summary: str | None
    created_at: str
