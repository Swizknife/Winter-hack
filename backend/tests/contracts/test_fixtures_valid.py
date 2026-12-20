"""Every golden fixture must load into its contract model and satisfy recipe invariants 1-5.

Fixtures are owned by M3 (contracts/fixtures/gajar_ka_halwa/, due at G0). Until they exist this
module skips; CI at G0 must make "no fixtures" a failure (see m2-work.md).
"""

import itertools
import json
from pathlib import Path

import pytest

from backend.app.contracts.models import AnswersRequest, EvidenceBundle, Job, Recipe, Transcript

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"

pytestmark = pytest.mark.skipif(not FIXTURES.is_dir(), reason="M3 fixtures not delivered yet (G0)")


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def recipe_problems(recipe: Recipe, bundle: EvidenceBundle, duration_s: float) -> list[str]:
    """Recipe-level invariants 1-5 (contract §5.5)."""
    problems: list[str] = []
    evidence_ids = {e.id for e in bundle.evidence}

    def cited(owner: str, ids: list[str]) -> None:
        problems.extend(
            f"1: {owner} cites unknown evidence {i}" for i in ids if i not in evidence_ids
        )

    def in_range(owner: str, *times: float) -> None:
        problems.extend(
            f"2: {owner} time {t} outside 0..{duration_s}"
            for t in times
            if not 0 <= t <= duration_s
        )

    ingredient_ids = {i.id for i in recipe.ingredients}
    step_ids = {s.id for s in recipe.steps}
    observation_ids = {o.id for o in bundle.observations}
    targets = {"ingredient": ingredient_ids, "step": step_ids, "observation": observation_ids}

    for ing in recipe.ingredients:
        cited(ing.id, ing.evidence_ids)
        cited(f"{ing.id}.quantity", ing.quantity.evidence_ids)
    for step in recipe.steps:
        cited(step.id, step.evidence_ids)
        in_range(step.id, step.start_s, step.end_s)
        problems.extend(
            f"4: {step.id} references unknown ingredient {i}"
            for i in step.ingredient_ids
            if i not in ingredient_ids
        )
        for cp in step.visual_checkpoints:
            cited(f"{step.id}.checkpoint", cp.evidence_ids)
            in_range(f"{step.id}.checkpoint", cp.t_s)
    for c in recipe.clarifications:
        cited(c.id, c.evidence_ids)
        in_range(c.id, c.at_s)
        if c.target.id not in targets[c.target.type]:
            problems.append(f"4: {c.id} targets unknown {c.target.type} {c.target.id}")
    ordered = sorted(recipe.steps, key=lambda s: s.order)
    if [s.order for s in ordered] != list(range(1, len(ordered) + 1)):
        problems.append("3: step order values are not 1..n")
    for prev, cur in itertools.pairwise(ordered):
        if cur.start_s < prev.start_s - 1.0:
            problems.append(f"3: {cur.id} starts more than 1 s before {prev.id}")
    return problems  # invariant 5 is enforced by the Quantity validator at load time


def test_all_job_fixtures_load():
    files = sorted(FIXTURES.glob("job_*.json"))
    assert files, "no job_*.json fixtures found"
    for f in files:
        Job.model_validate(load(f.name))


def test_transcript_loads():
    Transcript.model_validate(load("transcript.json"))


def test_answers_fixture_loads():
    AnswersRequest.model_validate(load("answers_c01_tbsp.json"))


@pytest.mark.parametrize("name", ["recipe_v1.json", "recipe_v2.json"])
def test_recipes_satisfy_invariants(name):
    bundle = EvidenceBundle.model_validate(load("evidence_bundle.json"))
    recipe = Recipe.model_validate(load(name))
    duration = Job.model_validate(load("job_ready.json")).media.duration_s
    assert duration is not None
    assert recipe_problems(recipe, bundle, duration) == []
