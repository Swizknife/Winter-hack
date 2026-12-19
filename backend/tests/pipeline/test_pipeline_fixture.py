"""The whole analysis in fixture mode (docs/AI_PIPELINE.md §6): transcript and frames in,
``recipe_v1.json`` out.

speech_normalize → vision → align → synthesize → validate, every model replaced by its replay fake.
The recorded draft gives the ghee as "1 tbsp", as a careless model would; the pipeline has to turn
that into one estimated spoonful and the
question ``c-01``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.app.pipeline.agents.synthesize import synthesize_job_recipe
from backend.app.pipeline.alignment.stage import align_job_evidence
from backend.app.pipeline.context import CallBudget
from backend.app.pipeline.fakes import (
    FakeEmbedder,
    FakeTextModel,
    FakeVision,
    MemoryRecipes,
    MemoryStore,
)
from backend.app.pipeline.keys import (
    evidence_bundle_key,
    frames_key,
    observations_key,
    transcript_key,
)
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.speech.normalize_llm import normalize_job_speech
from backend.app.pipeline.validation.stage import validate_job_recipe
from backend.app.pipeline.vision.analyze import analyze_job_vision

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
STANDARD = {"g", "kg", "ml", "l", "tsp", "tbsp", "cup", "piece"}


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def run(
    tmp_path: Path, *, observations: bool = False, **vision: Any
) -> tuple[dict[str, Any], dict[str, Any], Any]:
    """(recipe, evidence bundle, outcome). ``observations``: start from the hand-written ones
    instead of FakeVision."""
    store, budget, model, repository = MemoryStore(), CallBudget(), FakeTextModel(), MemoryRecipes()
    store.put_json(transcript_key(JOB), fixture("transcript.json"))
    store.put_json(frames_key(JOB), fixture("frames.json"))
    normalize_job_speech(JOB, store=store, text_model=model, budget=budget)
    if observations:
        store.put_json(observations_key(JOB), fixture("observations.json"))
    else:
        analyze_job_vision(JOB, store=store, vision=FakeVision(), budget=budget, **vision)
    align_job_evidence(
        JOB, store=store, embedder=FakeEmbedder(), embedding_model_id="fake", workdir=tmp_path
    )
    synthesize_job_recipe(JOB, store=store, text_model=model, budget=budget)
    outcome = validate_job_recipe(
        JOB,
        store=store,
        repository=repository,
        text_model=model,
        budget=budget,
        now=lambda: datetime(2026, 12, 18, 10, 6, 40, tzinfo=UTC),
    )
    recipe = repository.get_recipe(JOB)
    assert recipe is not None
    return wire(recipe), store.get_json(evidence_bundle_key(JOB)), outcome


def without_evidence_ids(x: Any) -> Any:
    """Evidence numbering depends on how many frames were cited, so recipes are compared without the
    ``e-`` IDs."""
    if isinstance(x, dict):
        return {k: without_evidence_ids(v) for k, v in x.items() if k != "evidenceIds"}
    return [without_evidence_ids(v) for v in x] if isinstance(x, list) else x


@pytest.mark.parametrize(
    "setup",
    [{"observations": True}, {"split_overflow": True}],
    ids=["golden-observations", "whole-pipeline"],
)
def test_the_fixture_run_gives_the_golden_recipe(tmp_path: Path, setup: dict[str, Any]) -> None:
    recipe, _, outcome = run(tmp_path, **setup)
    ours, golden = without_evidence_ids(recipe), without_evidence_ids(fixture("recipe_v1.json"))
    milk, wanted = ours["ingredients"][2], golden["ingredients"][2]
    assert milk.pop("notes") == "Seen at 01:11. The cook did not mention it."
    assert (
        wanted.pop("notes") == "Seen being poured at 01:11. The cook did not mention it."
    )  # worded by hand
    assert ours == golden
    assert (
        outcome.metrics["needs_review"] == 1.0
        and outcome.detail == "Recipe ready, with 1 question for you."
    )


def test_with_the_mds_frame_sampling_the_spoon_is_lost_but_nothing_is_invented(
    tmp_path: Path,
) -> None:
    """The default window sampling leaves f-018500 out (vision/windows.py), so nobody sees a
    spoon."""
    recipe, _, outcome = run(tmp_path)
    ghee = recipe["ingredients"][1]
    assert (
        ghee["quantity"]["status"],
        ghee["quantity"]["vagueUnit"],
        ghee["quantity"]["amount"],
    ) == (
        "estimated",
        "thoda_sa",
        None,
    )
    assert ghee["provenance"] == "spoken" and outcome.metrics["needs_review"] == 1.0
    assert [c["id"] for c in recipe["clarifications"]] == ["c-01"]


@pytest.mark.parametrize("setup", [{"observations": True}, {"split_overflow": True}, {}])
def test_the_contracts_recipe_invariants_hold(tmp_path: Path, setup: dict[str, Any]) -> None:
    recipe, bundle, _ = run(tmp_path, **setup)
    evidence = {e["id"]: e for e in bundle["evidence"]}
    ingredients = {i["id"] for i in recipe["ingredients"]}
    steps = recipe["steps"]
    cited = [
        x["evidenceIds"]
        for x in [
            *recipe["ingredients"],
            *steps,
            *recipe["clarifications"],
            *(i["quantity"] for i in recipe["ingredients"]),
            *(c for s in steps for c in s["visualCheckpoints"]),
        ]
    ]
    assert all(ids and set(ids) <= set(evidence) for ids in cited)  # 1
    assert all(0 <= s["startS"] <= s["endS"] <= 136.4 for s in steps)  # 2
    assert [s["order"] for s in steps] == list(range(1, len(steps) + 1))  # 3
    assert all(a["startS"] <= b["startS"] for a, b in zip(steps, steps[1:], strict=False))
    assert all(set(s["ingredientIds"]) <= ingredients for s in steps)  # 4
    assert all(
        c["target"]["id"] in ingredients | {s["id"] for s in steps}
        for c in recipe["clarifications"]
    )
    for i in recipe["ingredients"]:  # 5
        q = i["quantity"]
        assert q["unit"] is None or (q["unit"] in STANDARD and q["status"] == "observed")
        if q["status"] == "observed":
            said = " ".join(evidence[e]["textOriginal"] or "" for e in q["evidenceIds"])
            assert f"{q['amount']:g}" in said
