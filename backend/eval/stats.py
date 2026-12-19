"""Bootstrap intervals for A/B runs and Cohen's kappa for judge calibration (docs/EVALUATION.md
§5, §6)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Sequence

import numpy as np

KAPPA_MIN, KAPPA_SLACK = 0.7, 0.1


def paired_delta(
    a: Sequence[float], b: Sequence[float], resamples: int = 1000, seed: int = 0
) -> tuple[float, float, float]:
    """(mean of b - a, low, high): a 95 % interval from resampling videos."""
    if len(a) != len(b) or not a:
        raise ValueError("both runs need the same videos")
    delta = np.asarray(b, dtype=float) - np.asarray(a, dtype=float)
    rng = np.random.default_rng(seed)
    means = delta[rng.integers(0, len(delta), (resamples, len(delta)))].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(delta.mean()), float(low), float(high)


def cohen_kappa(a: Sequence[Hashable], b: Sequence[Hashable]) -> float:
    """Agreement beyond chance on categories. 1.0 when both raters only ever used one same
    category."""
    if len(a) != len(b) or not a:
        raise ValueError("both raters must score the same items")
    n = len(a)
    ca, cb = Counter(a), Counter(b)
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    expected = sum(ca[k] * cb[k] for k in ca) / n**2
    return 1.0 if expected == 1.0 else (observed - expected) / (1 - expected)


def weighted_kappa(a: Sequence[int], b: Sequence[int]) -> float:
    """Quadratic-weighted kappa for 1-5 scores: being off by one costs little, by four a lot."""
    if len(a) != len(b) or not a:
        raise ValueError("both raters must score the same items")
    n = len(a)
    observed = sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) / n
    expected = sum((x - y) ** 2 for x in a for y in b) / n**2
    return 1.0 if expected == 0 else 1 - observed / expected


def judge_is_trusted(judge_human: float, human_human: float) -> bool:
    floor = max(KAPPA_MIN, human_human - KAPPA_SLACK)
    return judge_human >= floor - 1e-9
