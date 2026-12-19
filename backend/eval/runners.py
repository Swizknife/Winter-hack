"""Where a video's results come from: the pipeline on the synthetic fixture, or what a live run
recorded (backend/eval/live.py).

``Results`` are the stored artifacts of one run. They are recorded by (video, config hash), and the
hash covers the prompt version, so a configuration that did not change is never paid for twice.

Recordings hold the words of consented people, so git ignores their folder. Everything about one
video is in one folder, which is what a withdrawal deletes (docs/EVALUATION.md §2).
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from backend.app.pipeline import keys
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
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.speech.normalize_llm import normalize_job_speech
from backend.app.pipeline.validation.stage import validate_job_recipe
from backend.app.pipeline.vision.analyze import analyze_job_vision
from backend.eval.dataset import FIXTURE_VIDEO, ROOT, Config, EvalError, load_config

FIXTURE_DIR = ROOT.parents[1] / "contracts" / "fixtures" / "gajar_ka_halwa"
CACHE = Path("fixtures") / "eval_cache"  # below the evaluation's root folder
JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
LIVE_ONLY = ("sampling", "calibration", "escalation", "effort", "models")


@dataclass(frozen=True)
class Results:
    """``models``: role → model ID, for a live run."""

    recipe: dict[str, Any]
    bundle: dict[str, Any]
    metrics: dict[str, Any]
    models: dict[str, str] = field(default_factory=dict)


class Runner(Protocol):
    def run(self, video: str, config: Config) -> Results: ...


class NotRecorded(EvalError):
    """A replay needs something that no live run recorded."""


class FixtureRunner:
    """The real pipeline code on the synthetic fixture, with every model replaced by its replay
    fake."""

    def run(self, video: str, config: Config) -> Results:
        if video != FIXTURE_VIDEO:
            raise EvalError(f"{video} is not the fixture")
        p, default = dict(config.pipeline), load_config("baseline").pipeline
        hidden = [o for o in LIVE_ONLY if p.pop(o) != default[o]]
        if hidden:
            raise EvalError(
                f"Config {config.name} changes {', '.join(hidden)}. The recorded fixture cannot "
                "show the effect of that, only a live run can."
            )
        store, budget, model, recipes = (
            MemoryStore(),
            CallBudget(),
            FakeTextModel(),
            MemoryRecipes(),
        )
        for key, name in (
            (keys.transcript_key(JOB), "transcript.json"),
            (keys.frames_key(JOB), "frames.json"),
        ):
            store.put_json(key, json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8")))
        mode, correct = p.pop("align_mode"), p.pop("asr_correction")
        stages: dict[str, Mapping[str, float]] = {}
        stages["speech_normalize"] = normalize_job_speech(
            JOB, store=store, text_model=model, budget=budget, asr_correction=correct
        ).metrics
        stages["vision"] = analyze_job_vision(
            JOB, store=store, vision=FakeVision(), budget=budget, **p
        ).metrics
        with tempfile.TemporaryDirectory() as work:
            stages["align"] = align_job_evidence(
                JOB,
                store=store,
                embedder=FakeEmbedder(),
                embedding_model_id="fake",
                workdir=Path(work),
                mode=mode,
            ).metrics
        stages["synthesize"] = synthesize_job_recipe(
            JOB, store=store, text_model=model, budget=budget
        ).metrics
        validate_job_recipe(
            JOB,
            store=store,
            repository=recipes,
            text_model=model,
            budget=budget,
            stage_metrics=stages,
        )
        return results_of(JOB, store, recipes)


def results_of(
    job_id: str, store: Any, recipes: MemoryRecipes, models: Mapping[str, str] | None = None
) -> Results:
    """What a finished job left behind."""
    recipe = recipes.get_recipe(job_id)
    if recipe is None:
        raise RuntimeError("the pipeline stored no recipe")
    return Results(
        wire(recipe),
        store.get_json(keys.evidence_bundle_key(job_id)),
        store.get_json(keys.metrics_key(job_id)),
        dict(models or {}),
    )


class CachedRunner:
    """Recorded results only. A missing recording is an error, never a live call."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, video: str, config: Config) -> Path:
        return self.root / video / f"{config.digest}.json"

    def run(self, video: str, config: Config) -> Results:
        path = self.path(video, config)
        if not path.is_file():
            raise NotRecorded(
                f"No recorded results for {video} with config {config.name}. Run it live once."
            )
        return Results(**json.loads(path.read_text(encoding="utf-8")))

    def save(self, video: str, config: Config, results: Results) -> None:
        path = self.path(video, config)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(results), ensure_ascii=False), encoding="utf-8")
