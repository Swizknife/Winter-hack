"""Deterministic recipe invariants 1-5 (INTEGRATION_CONTRACT §5.5). Owner: M2.

Returns issues instead of raising, so callers decide (PATCH /answers answers 422 with them).
Invariant 5 (Quantity rules, §5.4) is enforced by the model itself on construction.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.app.contracts.models import EvidenceBundle, Recipe

START_TOLERANCE_S = 1.0


@dataclass(frozen=True)
class Issue:
    target_ref: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"targetRef": self.target_ref, "message": self.message}


def check_recipe(
    recipe: Recipe,
    bundle: EvidenceBundle | None,
    duration_s: float | None,
    *,
    check_start_order: bool = True,
) -> list[Issue]:
    issues: list[Issue] = []
    evidence = {e.id for e in bundle.evidence} if bundle else None
    observations = {o.id for o in bundle.observations} if bundle else set()

    def cite(ref: str, ids: list[str]) -> None:  # invariant 1
        if evidence is None:
            return
        for eid in ids:
            if eid not in evidence:
                issues.append(Issue(ref, f"unknown evidence id {eid}"))

    def within(ref: str, t: float) -> None:  # invariant 2
        if duration_s is not None and not 0 <= t <= duration_s + 1e-6:
            issues.append(Issue(ref, f"timestamp {t} is outside the video"))

    ingredient_ids = {i.id for i in recipe.ingredients}
    step_ids = {s.id for s in recipe.steps}
    clarification_ids = {c.id for c in recipe.clarifications}

    for ing in recipe.ingredients:
        cite(ing.id, ing.evidence_ids)
        cite(f"{ing.id}.quantity", ing.quantity.evidence_ids)
        cid = ing.quantity.clarification_id
        if cid is not None and cid not in clarification_ids:  # invariant 4
            issues.append(Issue(f"{ing.id}.quantity", f"unknown clarification {cid}"))

    orders = [s.order for s in recipe.steps]
    if orders != list(range(1, len(orders) + 1)):  # invariant 3
        issues.append(Issue("steps", "steps must be numbered 1..n in list order"))
    previous: float | None = None
    for step in recipe.steps:
        cite(step.id, step.evidence_ids)
        within(f"{step.id}.startS", step.start_s)
        within(f"{step.id}.endS", step.end_s)
        if step.end_s < step.start_s:
            issues.append(Issue(step.id, "step ends before it starts"))
        if (
            check_start_order
            and previous is not None
            and step.start_s < previous - START_TOLERANCE_S
        ):
            issues.append(Issue(step.id, "step starts before the previous step"))
        previous = step.start_s
        for ref in step.ingredient_ids:
            if ref not in ingredient_ids:
                issues.append(Issue(step.id, f"unknown ingredient {ref}"))
        for n, cp in enumerate(step.visual_checkpoints):
            cite(f"{step.id}.checkpoint{n}", cp.evidence_ids)
            within(f"{step.id}.checkpoint{n}", cp.t_s)

    for clar in recipe.clarifications:
        cite(clar.id, clar.evidence_ids)
        within(f"{clar.id}.atS", clar.at_s)
        target = clar.target
        known = {
            "ingredient": ingredient_ids,
            "step": step_ids,
            "observation": observations if bundle else {target.id},
        }[target.type]
        if target.id not in known:
            issues.append(Issue(clar.id, f"unknown {target.type} {target.id}"))
    return issues
