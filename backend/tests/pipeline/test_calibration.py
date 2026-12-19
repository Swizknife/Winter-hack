"""The calibration curves (docs/MODEL_STRATEGY.md §4 row 9): the isotonic fit, its file, and what
happens when there is none."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from backend.app.pipeline.calibration import isotonic
from backend.app.pipeline.calibration.isotonic import Curve, fit, load, save


def curve(x: tuple[float, ...], y: tuple[float, ...]) -> Curve:
    return Curve("vision", x, y, model_id="m", prompt_version="v1", samples=10, videos=2)


def test_neighbours_in_the_wrong_order_are_pooled() -> None:
    samples = [(0.2, False), (0.4, True), (0.6, False), (0.8, True), (0.9, True)]
    assert fit(samples) == ((0.2, 0.4, 0.6, 0.8, 0.9), (0.0, 0.5, 0.5, 1.0, 1.0))


def test_the_fit_is_the_best_rising_one() -> None:
    """Against every rising curve on a coarse grid: none has a smaller squared error."""
    rng = random.Random(3)  # noqa: S311 - test data
    samples = [(x / 4, rng.random() < x / 4) for x in range(1, 4) for _ in range(7)]
    made = curve(*fit(samples))

    def error(a: float, b: float, c: float) -> float:
        at = {0.25: a, 0.5: b, 0.75: c}
        return sum((at[x] - right) ** 2 for x, right in samples)

    best = error(made(0.25), made(0.5), made(0.75))
    grid = [i / 20 for i in range(21)]
    others = [error(a, b, c) for a in grid for b in grid for c in grid if a <= b <= c]
    assert best <= min(others) + 1e-6


def test_a_higher_confidence_never_becomes_a_lower_one() -> None:
    rng = random.Random(1)  # noqa: S311 - test data
    samples = [(round(rng.random(), 2), rng.random() < 0.6) for _ in range(300)]
    made = curve(*fit(samples))
    values = [made(i / 200) for i in range(201)]
    assert values == sorted(values) and all(0 <= v <= 1 for v in values)


def test_a_curve_is_straight_between_its_points_and_flat_outside() -> None:
    made = curve((0.5, 0.9), (0.2, 0.6))
    assert [made(c) for c in (0.0, 0.5, 0.7, 0.9, 1.0)] == [0.2, 0.2, 0.4, 0.6, 0.6]


@pytest.mark.parametrize(
    ("x", "y"),
    [
        ((), ()),
        ((0.1, 0.2), (0.1,)),
        ((0.2, 0.1), (0.1, 0.2)),
        ((0.1, 0.2), (0.5, 0.4)),
        ((0.1, 0.2), (0.5, 1.4)),
    ],
)
def test_what_is_not_a_calibration_curve_is_refused(
    x: tuple[float, ...], y: tuple[float, ...]
) -> None:
    with pytest.raises(ValueError, match="not a calibration curve"):
        curve(x, y)


def test_a_curve_survives_its_file(tmp_path: Path) -> None:
    made = curve((0.5, 0.9), (0.2, 0.6))
    assert save(made, tmp_path / "models") == tmp_path / "models" / "vision.json"
    assert load("vision", tmp_path / "models") == made


def test_a_missing_curve_and_a_damaged_one_are_told_apart(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load("vision", tmp_path)
    (tmp_path / "vision.json").write_text(json.dumps({"x": [0.1]}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a calibration curve"):
        load("vision", tmp_path)


def test_every_curve_in_the_repository_says_what_it_was_fitted_on() -> None:
    """None is there before the first labelled videos. One without its source must never appear."""
    for path in isotonic.MODELS.glob("*.json"):
        made = load(path.stem)
        assert made.signal == path.stem in isotonic.SIGNALS
        assert made.samples > 0 and made.videos > 0 and made.model_id and made.prompt_version


def test_nothing_to_fit_is_an_error() -> None:
    with pytest.raises(ValueError, match="nothing to fit"):
        fit([])
