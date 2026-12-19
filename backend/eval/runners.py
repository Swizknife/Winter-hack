"""Where a video's results come from: the fixture pipeline, the cache, or (after G1) a live run.

``Results`` are the stored artifacts of one run. Live results are cached by (video, config hash,
prompt version), so a
configuration that did not change is never paid for twice. The cache holds transcripts of
consented videos: see
docs/EVALUATION.md §2 for what withdrawal deletes.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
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
from backend.eval.dataset import FIXTURE_VIDEO, ROOT, Config, EvalError

FIXTURE_DIR = ROOT.parents[1] / "contracts" / "fixtures" / "gajar_ka_halwa"
CACHE = ROOT / "fixtures" / "eval_cache"
JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
# docs/COST_MODEL.md §4: pipeline, two judges with about ten batches, embeddings.
USD_PER_VIDEO, USD_JUDGES_PER_VIDEO = 2.45, 0.21


@dataclass(frozen=True)
class Results:
    recipe: dict[str, Any]
    bundle: dict[str, Any]
    metrics: dict[str, Any]


class Runner(Protocol):
    def run(self, video: str, config: Config) -> Results: ...


class FixtureRunner:
    """The real pipeline code on the synthetic fixture, with every model replaced by its replay
    fake."""

    def run(self, video: str, config: Config) -> Results:
        if video != FIXTURE_VIDEO:
            raise EvalError(f"{video} is not the fixture")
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
        p = dict(config.pipeline)
        mode = p.pop("align_mode")
        stages: dict[str, Mapping[str, float]] = {}
        stages["speech_normalize"] = normalize_job_speech(
            JOB, store=store, text_model=model, budget=budget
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
        recipe = recipes.get_recipe(JOB)
        if recipe is None:
            raise EvalError("the pipeline stored no recipe")
        return Results(
            wire(recipe),
            store.get_json(keys.evidence_bundle_key(JOB)),
            store.get_json(keys.metrics_key(JOB)),
        )


class CachedRunner:
    """Recorded results only. A missing recording is an error, never a live call."""

    def __init__(self, root: Path = CACHE) -> None:
        self.root = root

    def path(self, video: str, config: Config) -> Path:
        return self.root / config.digest / f"{video}.json"

    def run(self, video: str, config: Config) -> Results:
        path = self.path(video, config)
        if not path.is_file():
            raise EvalError(
                f"No recorded results for {video} with config {config.name}. Run it live once."
            )
        return Results(**json.loads(path.read_text(encoding="utf-8")))

    def save(self, video: str, config: Config, results: Results) -> None:
        path = self.path(video, config)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(results), ensure_ascii=False), encoding="utf-8")


class LiveRunner:
    """Wraps a real run with the cache and the spending cap. Stops before the next video once the
    cap is reached."""

    def __init__(self, inner: Runner, cache: CachedRunner, cap_usd: float) -> None:
        self.inner, self.cache, self.cap_usd, self.spent = inner, cache, cap_usd, 0.0

    def run(self, video: str, config: Config) -> Results:
        if self.cache.path(video, config).is_file():
            return self.cache.run(video, config)
        if self.spent >= self.cap_usd:
            raise BudgetReached(
                f"Spent ${self.spent:.2f} of ${self.cap_usd:.2f}. Stopped before {video}."
            )
        results = self.inner.run(video, config)
        self.cache.save(video, config, results)
        from backend.eval.metrics.ops import ops_metrics

        cost = ops_metrics(results.metrics)["cost_usd"]
        self.spent += USD_PER_VIDEO if cost is None else cost
        return results


class BudgetReached(EvalError):
    pass


def check_live(videos: int, env: Mapping[str, str] = os.environ) -> float:
    """The spending cap, after refusing a live run that would break a rule of EVALUATION.md
    §5-§7."""
    runtime, judge = (
        env.get("EMBEDDING_MODEL_ID"),
        env.get("EVAL_EMBEDDING_MODEL_ID", "cohere.embed-v4:0"),
    )
    if runtime == judge:
        raise EvalError("EVAL_EMBEDDING_MODEL_ID must differ from EMBEDDING_MODEL_ID.")
    cap = float(env.get("EVAL_BUDGET_USD", "25"))
    estimate = videos * (USD_PER_VIDEO + USD_JUDGES_PER_VIDEO)
    if estimate > cap:
        raise EvalError(
            f"Estimated ${estimate:.2f} for {videos} videos, above EVAL_BUDGET_USD={cap:g}."
        )
    return cap
