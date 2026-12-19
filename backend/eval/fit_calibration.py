"""Fit the curve behind CALIBRATION: ``python -m backend.eval.fit_calibration``.

It reads the recorded baseline runs of the **dev** videos, so run those live first. Each ingredient
the vision model saw is one sample: its confidence, and whether the label lists that ingredient for
the video. That misses one kind of mistake, taking an ingredient of the recipe for another one of
the same recipe, so the curve is a little kinder than the truth.

The curve belongs to one vision model and one prompt version. The worker refuses it for any other.
Whether it helps is for an A/B run to say: ``run_eval --config calibration_isotonic --compare
baseline``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from backend.app.pipeline.calibration.isotonic import MODELS, Curve, fit, save
from backend.app.pipeline.config import PROMPT_VERSION
from backend.eval.dataset import ROOT, EvalError, load_config, load_labels
from backend.eval.metrics.common import Json
from backend.eval.runners import CACHE, CachedRunner

# With fewer, the steps of an isotonic curve are noise. Both numbers are our own choice.
MIN_SAMPLES, MIN_VIDEOS = 60, 3


def samples_of(label: Json, bundle: Json) -> list[tuple[float, bool]]:
    """(confidence, was it right) of every ingredient that was seen and has a lexicon entry."""
    real = {i["lexiconId"] for i in label["ingredients"]}
    return [
        (float(o["confidence"]), o["lexiconId"] in real)
        for o in bundle["observations"]
        if o["kind"] == "ingredient" and o["lexiconId"]
    ]


def fit_vision(root: Path = ROOT) -> Curve:
    config, recorded = load_config("baseline", root), CachedRunner(root / CACHE)
    if config.pipeline["calibration"]:
        raise EvalError("The baseline is calibrated already. A curve needs the raw confidence.")
    samples: list[tuple[float, bool]] = []
    labels, models = load_labels("dev", root), set()
    for label in labels:
        results = recorded.run(label["videoId"], config)
        models.add(results.models.get("vision", ""))
        samples += samples_of(label, results.bundle)
    if len(models) != 1:
        raise EvalError("The dev videos were recorded with different vision models.")
    right = sum(ok for _, ok in samples)
    if len(samples) < MIN_SAMPLES or len(labels) < MIN_VIDEOS or right in (0, len(samples)):
        raise EvalError(
            f"{len(samples)} ingredients ({right} right) in {len(labels)} dev videos are not "
            f"enough. It takes {MIN_SAMPLES} in {MIN_VIDEOS} videos, right and wrong ones."
        )
    x, y = fit(samples)
    return Curve("vision", x, y, models.pop(), PROMPT_VERSION, len(samples), len(labels))


def main(*, root: Path = ROOT, out: Path = MODELS) -> int:
    try:
        curve = fit_vision(root)
    except EvalError as exc:
        print(f"Cannot fit: {exc}", file=sys.stderr)
        return 2
    print(f"{save(curve, out)}: {curve.samples} ingredients in {curve.videos} videos")
    print("Now compare: run_eval --mode live --config calibration_isotonic --compare baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
