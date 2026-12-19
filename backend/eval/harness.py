"""Scores one run of one config: per video, the averages, the guardrails and the comparison with
the baseline."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from backend.app.pipeline.lexicon.loader import Lexicon, default_lexicon
from backend.eval.dataset import Config, EvalError
from backend.eval.judges.judge import Judge, disagreements, judge_metrics
from backend.eval.metrics.alignment import alignment_metrics
from backend.eval.metrics.asr import asr_metrics
from backend.eval.metrics.clarifications import clarification_metrics
from backend.eval.metrics.common import Embed, Json
from backend.eval.metrics.evidence import citation_metrics
from backend.eval.metrics.ingredients import ingredient_metrics, match_ingredients
from backend.eval.metrics.ops import ops_metrics
from backend.eval.metrics.quantities import quantity_metrics
from backend.eval.metrics.steps import match_steps, step_metrics
from backend.eval.metrics.translation import translation_metrics
from backend.eval.runners import Results, Runner
from backend.eval.stats import paired_delta

HEADLINE = {  # metric → how far it may drop against baseline.json
    "ingredient_f1": 0.02,
    "step_coverage": 0.02,
    "alignment_within_2s": 0.02,
    "clarification_f1": 0.02,
    "faithfulness": 0.2,
}
log = logging.getLogger(__name__)


def score_video(
    label: Json,
    results: Results,
    config: Config,
    embed: Embed,
    lexicon: Lexicon,
    judges: Sequence[Judge],
) -> tuple[Json, list[dict[str, str]]]:
    recipe, bundle = results.recipe, results.bundle
    judges = [j.for_video(label["videoId"]) for j in judges]
    tie = judges[0].same_ingredient if judges else None
    foods = match_ingredients(label, recipe, lexicon, embed, config.thresholds["ingredient"], tie)
    steps = match_steps(label, recipe, embed, config.thresholds["step"])
    scores = {j.name: s for j in judges if (s := j.holistic(label, recipe, bundle)) is not None}
    verdicts = {j.name: v for j in judges if (v := j.verdicts(recipe, bundle))}
    metrics = {
        **asr_metrics(label, bundle["transcript"], lexicon),
        **translation_metrics(label, bundle["transcript"], embed),
        **ingredient_metrics(label, recipe, foods),
        **quantity_metrics(label, recipe, bundle, foods),
        **step_metrics(label, recipe, steps),
        **alignment_metrics(label, recipe, bundle, foods, lexicon),
        **citation_metrics(recipe, bundle, label["durationS"]),
        **clarification_metrics(label, recipe, steps),
        **judge_metrics(scores, verdicts),
        **ops_metrics(results.metrics),
    }
    if judges:
        metrics["judge_unanswered"] = float(sum(j.unanswered for j in judges))
    return metrics, disagreements(label["videoId"], scores, verdicts)


def averages(videos: dict[str, Json]) -> Json:
    """Mean over the videos a metric could be measured on, with that number of videos."""
    out: Json = {}
    for name in sorted({k for m in videos.values() for k in m}):
        values = [m[name] for m in videos.values() if isinstance(m.get(name), int | float)]
        if values:
            out[name] = {"mean": sum(values) / len(values), "videos": len(values)}
    return out


def evaluate(
    labels: Sequence[Json],
    config: Config,
    runner: Runner,
    embed: Embed,
    judges: Sequence[Judge] = (),
    lexicon: Lexicon | None = None,
) -> tuple[Json, list[dict[str, str]]]:
    """(report, rows for human review). A video that fails is counted and named, and the rest still
    run. An ``EvalError`` ends the run: it is about the evaluation, not about the pipeline."""
    videos: dict[str, Json] = {}
    errors: dict[str, str] = {}
    review: list[dict[str, str]] = []
    models: dict[str, str] = {}
    for label in labels:
        video = label["videoId"]
        try:
            results = runner.run(video, config)
            if videos and results.models != models:
                raise EvalError(
                    f"{video} was recorded with other models than the videos before it. Run live "
                    "with --fresh, so that all videos of the report are comparable."
                )
            models = results.models
            videos[video], rows = score_video(
                label, results, config, embed, lexicon or default_lexicon(), judges
            )
            review += rows
        except EvalError:
            raise
        except Exception as exc:
            log.warning("%s failed: %s", video, type(exc).__name__)
            errors[video] = type(exc).__name__  # the type only: a message could quote the video
    report: Json = {
        "config": config.name,
        "configHash": config.digest,
        "pipeline": config.pipeline,
        "thresholds": config.thresholds,
        "models": models,
        "judges": [j.name for j in judges],
        "videos": videos,
        "errors": errors,
        "averages": averages(videos),
    }
    report["guardrails"] = guardrails(report)
    return report, review


def guardrails(report: Json) -> Json:
    """The hard gates (EVALUATION.md §6). The worst video counts, not the average."""
    videos = report["videos"].values()
    checks = {
        "evaluated_something": bool(report["videos"]),
        "unsupported_exact_is_zero": all(m["unsupported_exact_rate"] == 0 for m in videos),
        "citations_all_valid": all(m["citation_validity"] == 1 for m in videos),
        "no_pipeline_errors": not report["errors"],
    }
    return {"passed": all(checks.values()), **checks}


def regressions(report: Json, baseline: Json) -> list[str]:
    """Headline metrics that dropped more than allowed, or that are no longer measured."""
    out = []
    for name, tolerance in HEADLINE.items():
        before = baseline["averages"].get(name)
        if before is None:
            continue
        after = report["averages"].get(name)
        if after is None:
            out.append(f"{name}: not measured any more")
        elif after["mean"] < before["mean"] - tolerance - 1e-9:
            out.append(f"{name}: {before['mean']:.3f} -> {after['mean']:.3f}")
    return out


def compare(a: Json, b: Json) -> dict[str, dict[str, Any]]:
    """A/B: the change from ``a`` to ``b`` per metric, on the videos both measured, with a 95 %
    interval."""
    out: dict[str, dict[str, Any]] = {}
    for name in sorted(set(a["averages"]) & set(b["averages"])):
        shared = [
            v
            for v in a["videos"]
            if all(isinstance(r["videos"].get(v, {}).get(name), int | float) for r in (a, b))
        ]
        if shared:
            delta, low, high = paired_delta(
                [a["videos"][v][name] for v in shared], [b["videos"][v][name] for v in shared]
            )
            out[name] = {"delta": delta, "low": low, "high": high, "videos": len(shared)}
    return out
