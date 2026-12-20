"""Apply clarification answers and user edits to a recipe (API.md §2.11). Owner: M2.

Pure: takes the current version and returns the next one (or raises ApiError). Rules:
- Every user quantity is `confirmed` (with a clarification record) or `unknown`. A user can never
  create `observed` (or `estimated`, which is the pipeline's statement about uncertainty).
- References stay consistent: removed ingredients leave every step; clarifications about removed
  items are dropped; steps are renumbered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Annotated, Any

from pydantic import Field, Strict, ValidationError

from backend.app.contracts.enums import (
    AnswerChoice,
    ClarificationKind,
    ClarificationStatus,
    Provenance,
    QtyStatus,
    RecipeAuthor,
    StandardUnit,
    ValidationStatus,
)
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import (
    AnswerItem,
    AnswersRequest,
    Clarification,
    ClarificationAnswer,
    ClarificationTarget,
    ContractModel,
    EditItem,
    EvidenceBundle,
    Ingredient,
    Quantity,
    Recipe,
)

UNIT_WORDS = {"tsp": "teaspoon", "tbsp": "tablespoon", "cup": "cup", "piece": "piece"}


def _bad(message: str, **details: Any) -> ApiError:
    return ApiError(ErrorCode.INVALID_REQUEST, message, details=details)


# --------------------------------------------------------------------------- edit value schemas
class _UserQuantity(ContractModel):
    """What a user may type. The server turns it into a contract Quantity (it owns the
    clarification id, so `confirmed` cannot be validated as a Quantity on input)."""

    amount: Annotated[float, Strict(), Field(gt=0)] | None = None
    unit: StandardUnit | None = None
    vague_unit: str | None = None
    status: QtyStatus


class _UpdateIngredient(ContractModel):
    name: str | None = None
    quantity: _UserQuantity | None = None


class _UpdateStep(ContractModel):
    instruction_en: str | None = None
    instruction_original: str | None = None


class _AddIngredient(ContractModel):
    name: str
    quantity: _UserQuantity


class _Reorder(ContractModel):
    order: list[str]


class _Title(ContractModel):
    title: str


class _Empty(ContractModel):
    pass


_VALUE_MODELS: dict[str, type[ContractModel]] = {
    "update_ingredient": _UpdateIngredient,
    "update_step": _UpdateStep,
    "remove_ingredient": _Empty,
    "remove_step": _Empty,
    "add_ingredient": _AddIngredient,
    "reorder_steps": _Reorder,
    "update_title": _Title,
}


def _value(edit: EditItem) -> Any:
    try:
        return _VALUE_MODELS[edit.op].model_validate(edit.value)
    except ValidationError as exc:
        fields = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        raise _bad(f"Invalid value for {edit.op}.", fields=fields) from None


def _amount(q: Quantity) -> str:
    if q.amount is None:
        return ""
    return f"{q.amount:g}"


def _describe(q: Quantity) -> str:
    if q.status is QtyStatus.UNKNOWN:
        return "unknown"
    unit = q.unit.value if q.unit else (q.vague_unit or "")
    return f"{_amount(q)} {UNIT_WORDS.get(unit, unit)}".strip()


@dataclass
class Outcome:
    recipe: Recipe
    summary: list[str] = field(default_factory=list)


class AnswerApplier:
    def __init__(self, current: Recipe, bundle: EvidenceBundle | None, now: str) -> None:
        self._r = current.model_copy(deep=True)
        self._bundle = bundle
        self._now = now
        self._summary: list[str] = []
        self._reordered = False

    @property
    def reordered(self) -> bool:
        return self._reordered

    # ------------------------------------------------------------------ entry point
    def apply(self, req: AnswersRequest) -> Outcome:
        for ans in req.answers:
            self._answer(ans)
        for edit in req.edits:
            self._edit(edit)
        r = self._r
        blocking_open = any(
            c.blocking and c.status is ClarificationStatus.OPEN for c in r.clarifications
        )
        r.validation = r.validation.model_copy(
            update={
                "status": ValidationStatus.NEEDS_REVIEW
                if blocking_open
                else ValidationStatus.PASSED
            }
        )
        r.version = r.version + 1
        r.parent_version = r.version - 1
        r.created_by = RecipeAuthor.USER
        r.created_at = self._now
        r.change_summary = "; ".join(self._summary) + "." if self._summary else None
        try:  # re-validate everything (Quantity invariant, nested models)
            recipe = Recipe.model_validate(r.model_dump(by_alias=True, mode="json"))
        except ValidationError as exc:
            issues = [
                {"targetRef": ".".join(map(str, e["loc"])), "message": e["msg"]}
                for e in exc.errors()
            ]
            raise ApiError(
                ErrorCode.INVALID_REQUEST,
                "These changes would make the recipe inconsistent.",
                details={"issues": issues},
                status=422,
            ) from None
        return Outcome(recipe, self._summary)

    # ------------------------------------------------------------------ lookups
    def _clarification(self, cid: str) -> Clarification:
        for c in self._r.clarifications:
            if c.id == cid:
                return c
        raise _bad(f"Unknown clarification {cid}.", clarificationId=cid)

    def _ingredient(self, iid: str | None) -> Ingredient:
        for i in self._r.ingredients:
            if i.id == iid:
                return i
        raise _bad(f"Unknown ingredient {iid}.", targetId=iid)

    def _step_index(self, sid: str | None) -> int:
        for n, s in enumerate(self._r.steps):
            if s.id == sid:
                return n
        raise _bad(f"Unknown step {sid}.", targetId=sid)

    # ------------------------------------------------------------------ answers
    def _answer(self, ans: AnswerItem) -> None:
        clar = self._clarification(ans.clarification_id)
        if clar.status is not ClarificationStatus.OPEN:
            raise _bad(f"Clarification {clar.id} is already {clar.status.value}.")
        choice = ans.choice
        allowed = {
            AnswerChoice.CUSTOM: clar.allow_custom,
            AnswerChoice.KEEP_APPROXIMATE: clar.allow_keep_approximate,
            AnswerChoice.UNKNOWN: clar.allow_unknown,
        }
        if not allowed.get(choice, True):
            raise _bad(f"'{choice.value}' is not an allowed answer for {clar.id}.")
        target = clar.target
        quantity_choice = choice in {
            AnswerChoice.OPTION,
            AnswerChoice.CUSTOM,
            AnswerChoice.KEEP_APPROXIMATE,
            AnswerChoice.UNKNOWN,
        }
        if quantity_choice and (target.type != "ingredient" or target.field != "quantity"):
            raise _bad(f"'{choice.value}' only answers an ingredient quantity question.")

        if choice is AnswerChoice.OPTION:
            option = next((o for o in clar.options if o.id == ans.option_id), None)
            if option is None or option.quantity is None:
                raise _bad(f"Unknown option {ans.option_id} for {clar.id}.")
            ing = self._ingredient(target.id)
            ing.quantity = option.quantity.model_copy(
                update={"status": QtyStatus.CONFIRMED, "clarification_id": clar.id}
            )
            ing.notes = None
            self._summary.append(
                f"Answered {clar.id}: the {ing.name.lower()} was"
                f" {_amount(ing.quantity)} {option.label.lower()}".replace("  ", " ")
            )
        elif choice is AnswerChoice.CUSTOM:
            if ans.custom_quantity is None:
                raise _bad("customQuantity is required for a custom answer.")
            ing = self._ingredient(target.id)
            q = ans.custom_quantity
            ing.quantity = q.model_copy(
                update={
                    "status": QtyStatus.CONFIRMED,
                    "clarification_id": clar.id,
                    "evidence_ids": q.evidence_ids or ing.quantity.evidence_ids,
                }
            )
            ing.notes = None
            self._summary.append(
                f"Answered {clar.id}: the {ing.name.lower()} was {_describe(ing.quantity)}"
            )
        elif choice is AnswerChoice.UNKNOWN:
            ing = self._ingredient(target.id)
            ing.quantity = Quantity(
                status=QtyStatus.UNKNOWN,
                descriptor_original=ing.quantity.descriptor_original,
                evidence_ids=ing.quantity.evidence_ids,
                clarification_id=clar.id,
            )
            ing.notes = None
            self._summary.append(f"Answered {clar.id}: the {ing.name.lower()} amount is unknown")
        elif choice is AnswerChoice.KEEP_APPROXIMATE:
            self._summary.append(f"Answered {clar.id}: kept as approximate")
        elif choice is AnswerChoice.CORRECT_TEXT:
            if not ans.text or not ans.text.strip():
                raise _bad("text is required for correct_text.")
            self._correct_text(clar.target, ans.text.strip())
            self._summary.append(f"Answered {clar.id}: corrected the text")
        else:  # CONFIRM
            self._summary.append(f"Answered {clar.id}: confirmed")

        clar.status = ClarificationStatus.ANSWERED
        clar.answer = ClarificationAnswer(
            choice=choice,
            option_id=ans.option_id,
            custom_quantity=ans.custom_quantity,
            text=ans.text,
            answered_at=self._now,
        )

    def _correct_text(self, target: ClarificationTarget, text: str) -> None:
        if target.type == "ingredient" and target.field == "name":
            ing = self._ingredient(target.id)
            ing.name = text
            ing.provenance = Provenance.USER
        elif target.type == "step" and target.field == "instruction_en":
            step = self._r.steps[self._step_index(target.id)]
            step.instruction_en = text
            step.provenance = Provenance.USER
        elif target.type == "observation":
            pass  # observations live in the evidence bundle; the correction is kept in the answer
        else:
            raise _bad(f"Cannot correct {target.type}.{target.field}.")

    # ------------------------------------------------------------------ edits
    def _edit(self, edit: EditItem) -> None:
        value = _value(edit)
        r = self._r
        if isinstance(value, _UpdateIngredient):
            ing = self._ingredient(edit.target_id)
            if value.name is not None:
                ing.name = value.name.strip() or ing.name
            if value.quantity is not None:
                ing.quantity = self._user_quantity(ing, value.quantity)
                ing.notes = None
            self._summary.append(f"Edited ingredient {ing.id}")
        elif isinstance(value, _UpdateStep):
            step = r.steps[self._step_index(edit.target_id)]
            if value.instruction_en is not None:
                step.instruction_en = value.instruction_en
            if value.instruction_original is not None:
                step.instruction_original = value.instruction_original
            self._summary.append(f"Edited step {step.id}")
        elif isinstance(value, _AddIngredient):
            new_id = self._next_id("i", [i.id for i in r.ingredients])
            ing = Ingredient(
                id=new_id,
                name=value.name.strip(),
                name_original=None,
                lexicon_id=None,
                quantity=Quantity(status=QtyStatus.UNKNOWN),
                evidence_ids=[],
                provenance=Provenance.USER,
                notes=None,
            )
            r.ingredients.append(ing)
            ing.quantity = self._user_quantity(ing, value.quantity)
            self._summary.append(f"Added ingredient {ing.name.lower()}")
        elif edit.op == "remove_ingredient":
            ing = self._ingredient(edit.target_id)
            r.ingredients = [i for i in r.ingredients if i.id != ing.id]
            for step in r.steps:
                step.ingredient_ids = [x for x in step.ingredient_ids if x != ing.id]
            r.clarifications = [
                c
                for c in r.clarifications
                if not (c.target.type == "ingredient" and c.target.id == ing.id)
            ]
            self._summary.append(f"Removed ingredient {ing.name.lower()}")
        elif edit.op == "remove_step":
            n = self._step_index(edit.target_id)
            removed = r.steps.pop(n)
            for order, step in enumerate(r.steps, start=1):
                step.order = order
            r.clarifications = [
                c
                for c in r.clarifications
                if not (c.target.type == "step" and c.target.id == removed.id)
            ]
            self._summary.append(f"Removed step {removed.order}")
        elif isinstance(value, _Reorder):
            current = [s.id for s in r.steps]
            if sorted(value.order) != sorted(current) or len(set(value.order)) != len(current):
                raise _bad("order must list every step exactly once.")
            by_id = {s.id: s for s in r.steps}
            r.steps = [by_id[sid] for sid in value.order]
            for order, step in enumerate(r.steps, start=1):
                step.order = order
            self._reordered = True
            self._summary.append("Reordered steps")
        elif isinstance(value, _Title):
            if not value.title.strip():
                raise _bad("title cannot be empty.")
            r.title = value.title.strip()
            self._summary.append("Renamed the recipe")

    def _user_quantity(self, ing: Ingredient, q: _UserQuantity) -> Quantity:
        """A user-entered quantity: confirmed (with a user clarification record) or unknown."""
        if q.status is QtyStatus.UNKNOWN:
            return Quantity(status=QtyStatus.UNKNOWN, evidence_ids=ing.quantity.evidence_ids)
        if q.status is not QtyStatus.CONFIRMED:
            raise _bad("A quantity you enter must be confirmed or unknown.", status=q.status.value)
        if q.amount is None or (q.unit is None and q.vague_unit is None):
            raise _bad("A confirmed quantity needs an amount and a unit.")
        if q.unit is not None and q.vague_unit is not None:
            raise _bad("Give either a unit or a vague unit, not both.")
        evidence = list(dict.fromkeys(ing.quantity.evidence_ids or ing.evidence_ids))
        if not evidence:
            # Contract: Clarification.evidenceIds needs >= 1 item (see backend/m2-work.md O16).
            raise ApiError(
                ErrorCode.INVALID_REQUEST,
                "An exact amount needs a moment in the video to point to. Leave it as unknown.",
                details={"issues": [{"targetRef": f"{ing.id}.quantity", "message": "no evidence"}]},
                status=422,
            )
        cid = self._next_id("c-u", [c.id for c in self._r.clarifications])
        self._r.clarifications.append(
            Clarification(
                id=cid,
                kind=ClarificationKind.QUANTITY,
                target=ClarificationTarget(type="ingredient", id=ing.id, field="quantity"),
                question=f"You set the amount of {ing.name}.",
                at_s=self._first_time(evidence),
                evidence_ids=evidence,
                options=[],
                allow_custom=True,
                allow_keep_approximate=False,
                allow_unknown=True,
                blocking=False,
                status=ClarificationStatus.ANSWERED,
                answer=ClarificationAnswer(
                    choice=AnswerChoice.CUSTOM,
                    option_id=None,
                    custom_quantity=None,
                    text=None,
                    answered_at=self._now,
                ),
            )
        )
        return Quantity(
            amount=q.amount,
            unit=q.unit,
            vague_unit=q.vague_unit,
            status=QtyStatus.CONFIRMED,
            evidence_ids=evidence,
            clarification_id=cid,
        )

    def _first_time(self, evidence_ids: list[str]) -> float:
        if self._bundle is None:
            return 0.0
        times = [e.start_s for e in self._bundle.evidence if e.id in set(evidence_ids)]
        return min(times) if times else 0.0

    @staticmethod
    def _next_id(prefix: str, existing: list[str]) -> str:
        pattern = re.compile(rf"^{re.escape(prefix)}-?(\d+)$")
        numbers = [int(m.group(1)) for x in existing if (m := pattern.match(x))]
        n = max(numbers, default=0) + 1
        return f"{prefix}{n:02d}" if prefix.endswith("-u") else f"{prefix}-{n:02d}"
