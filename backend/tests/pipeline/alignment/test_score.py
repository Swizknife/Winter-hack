"""alignment/score.py and alignment/weights.py (docs/AI_PIPELINE.md §2.7): the parts of a pair's
score."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from alignkit import sn, sp

from backend.app.pipeline.alignment.score import (
    Parts,
    combine,
    cosine,
    gap_s,
    ingredient_conflict,
    lexicon_match,
    temporal,
)
from backend.app.pipeline.alignment.weights import DEFAULT_PATH, Weights, load_weights


def test_the_default_weights_are_the_mds_and_the_file_is_versioned() -> None:
    w = load_weights()
    assert (w.version, w.w_t, w.w_s, w.w_x, w.w_l) == (1, 0.4, 0.25, 0.2, 0.15)
    assert json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))["version"] == 1


@pytest.mark.parametrize(
    "values",
    [
        (0.5, 0.5, 0.5, 0.5),
        (0.4, 0.25, 0.2, 0.1),
        (-0.1, 0.5, 0.3, 0.3),
        (math.nan, 0.4, 0.3, 0.3),
        (1.0, 0.0, 0.0, 0.1),
    ],
)
def test_weights_must_be_non_negative_and_sum_to_one(
    values: tuple[float, float, float, float],
) -> None:
    with pytest.raises(ValueError, match="sum to 1"):
        Weights(1, *values)


def test_weights_file_can_be_replaced(tmp_path: Path) -> None:
    path = tmp_path / "w.json"
    path.write_text(
        '{"version": 2, "w_t": 0.5, "w_s": 0.2, "w_x": 0.2, "w_l": 0.1}', encoding="utf-8"
    )
    assert load_weights(path) == Weights(2, 0.5, 0.2, 0.2, 0.1)


@pytest.mark.parametrize(
    ("a", "b", "gap"),
    [
        ((0, 5), (3, 8), 0.0),
        ((0, 5), (5, 8), 0.0),
        ((0, 5), (7, 8), 2.0),
        ((7, 8), (0, 5), 2.0),
        ((0, 10), (2, 3), 0.0),
    ],
)
def test_gap_between_time_ranges(
    a: tuple[float, float], b: tuple[float, float], gap: float
) -> None:
    assert gap_s(*a, *b) == gap


def test_temporal_is_one_on_overlap_falls_to_zero_at_the_pad_and_is_none_beyond() -> None:
    u = sp("u-1", 10.0, 12.0)
    assert temporal(u, sn("v-1", 11.0), 3.0) == 1.0 and temporal(u, sn("v-1", 12.0), 3.0) == 1.0
    assert temporal(u, sn("v-1", 13.5), 3.0) == pytest.approx(0.5)
    assert temporal(u, sn("v-1", 15.0), 3.0) == pytest.approx(0.0)
    assert temporal(u, sn("v-1", 15.01), 3.0) is None
    assert temporal(u, sn("v-1", 8.5), 3.0) == pytest.approx(0.5)


def test_cosine_is_clipped_to_zero_and_one_and_ignores_length() -> None:
    a = np.array([1.0, 2.0, 3.0])
    assert cosine(a, a * 7) == pytest.approx(1.0)
    assert cosine(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == 0.0
    assert cosine(np.array([1.0, 0.0]), np.array([-1.0, 0.0])) == 0.0
    assert cosine(np.array([1.0, 1.0]), np.array([1.0, 0.0])) == pytest.approx(math.sqrt(0.5))
    assert cosine(np.zeros(3), a) == 0.0 and cosine(None, a) == 0.0 and cosine(a, None) == 0.0


def test_lexicon_match_needs_the_same_ingredient_in_the_speech() -> None:
    u = sp("u-1", 0.0, 1.0, lexicon=["ghee", "carrot"])
    assert lexicon_match(u, sn("v-1", 0.0, lexicon="ghee")) == 1.0
    assert lexicon_match(u, sn("v-1", 0.0, lexicon="milk")) == 0.0
    assert lexicon_match(u, sn("v-1", 0.0, lexicon=None)) == 0.0
    assert lexicon_match(sp("u-2", 0.0, 1.0), sn("v-1", 0.0, lexicon="ghee")) == 0.0


def test_an_ingredient_conflict_needs_two_different_known_ingredients() -> None:
    sugar = sp("u-1", 0.0, 1.0, lexicon=["sugar"])
    assert ingredient_conflict(sugar, sn("v-1", 0.0, lexicon="milk"))
    assert not ingredient_conflict(sugar, sn("v-1", 0.0, lexicon="sugar"))
    assert not ingredient_conflict(sugar, sn("v-1", 0.0, lexicon=None))
    assert not ingredient_conflict(sp("u-2", 0.0, 1.0), sn("v-1", 0.0, lexicon="milk"))


def test_hybrid_is_the_weighted_sum_and_temporal_mode_is_the_temporal_part_alone() -> None:
    w = load_weights()
    parts = Parts(temporal=1.0, text_text=0.5, cross_modal=0.25, lexicon=1.0)
    assert combine(w, "hybrid", parts) == pytest.approx(0.4 + 0.125 + 0.05 + 0.15)
    assert combine(w, "temporal", parts) == 1.0
    assert combine(w, "hybrid", Parts(0.0, 0.0, 0.0, 0.0)) == 0.0
    assert combine(w, "hybrid", Parts(1.0, 1.0, 1.0, 1.0)) == 1.0
    assert combine(w, "hybrid", Parts(0.3333333333, 0.0, 0.0, 0.0)) == round(0.4 * 0.3333333333, 6)
