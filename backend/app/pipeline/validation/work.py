"""The recipe while it is being checked: rules and verdicts change it, then clarify.py and stage.py
build the Recipe."""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.app.contracts.models import Quantity, VisualCheckpoint
from backend.app.pipeline.schemas.recipe import IssueCode, ResolvedBy


@dataclass
class WorkIngredient:
    id: str
    ref: str
    name: str
    name_original: str | None
    lexicon_id: str | None
    quantity: Quantity
    evidence_ids: list[str]
    ask_amount: bool = False  # a quantity clarification is needed
    spoon_claimed: bool = False  # the draft said tsp or tbsp, so the question offers those two


@dataclass
class WorkStep:
    id: str
    instruction_en: str
    instruction_original: str | None
    evidence_ids: list[str]
    ingredient_ids: list[str]
    stated_duration: str | None
    checkpoints: dict[int, VisualCheckpoint] = field(
        default_factory=dict
    )  # position in the draft → checkpoint


@dataclass
class Issue:
    code: IssueCode
    target_ref: str
    message: str
    resolved_by: ResolvedBy
    asked: str | None = None  # ingredient or step id whose clarification the message should name


@dataclass
class Contradiction:
    """The verifier found evidence against a claim: the cook has to settle it."""

    target_id: str
    field: str  # "name" | "quantity" | "instruction_en"
    evidence_ids: list[str]


@dataclass
class Work:
    title: str
    title_original: str | None
    description: str | None
    servings: str | None
    ingredients: list[WorkIngredient] = field(default_factory=list)
    steps: list[WorkStep] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    contradictions: list[Contradiction] = field(default_factory=list)
    claims: set[str] = field(default_factory=set)  # every claim the draft made
    affected: set[str] = field(default_factory=set)  # the ones removed, weakened or rewritten
    unverified: set[str] = field(default_factory=set)  # the verifier gave no verdict

    def ingredient(self, ingredient_id: str) -> WorkIngredient | None:
        return next((i for i in self.ingredients if i.id == ingredient_id), None)

    def step(self, step_id: str) -> WorkStep | None:
        return next((s for s in self.steps if s.id == step_id), None)

    def remove_ingredient(self, ingredient_id: str) -> None:
        self.ingredients = [i for i in self.ingredients if i.id != ingredient_id]
        for s in self.steps:
            s.ingredient_ids = [i for i in s.ingredient_ids if i != ingredient_id]

    def affected_share(self) -> float:
        return len(self.affected & self.claims) / len(self.claims) if self.claims else 0.0

    def surviving(self) -> int:
        return len(self.claims - self.affected)
