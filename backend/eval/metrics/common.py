"""Helpers shared by the metrics."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

Json = dict[str, Any]
Embed = Callable[[list[str]], list[list[float]]]


def ratio(part: float, whole: float) -> float | None:
    return part / whole if whole else None


def f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None:
        return None
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def cosines(a: Sequence[str], b: Sequence[str], embed: Embed) -> np.ndarray:
    """Cosine similarity of every text in ``a`` with every text in ``b``."""
    if not a or not b:
        return np.zeros((len(a), len(b)))
    vectors = np.asarray(embed([*a, *b]), dtype=float)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit = np.divide(vectors, norms, out=np.zeros_like(vectors), where=norms > 0)
    return np.asarray(unit[: len(a)] @ unit[len(a) :].T)


def best_pairs(score: np.ndarray, minimum: float) -> list[tuple[int, int]]:
    """One-to-one pairs with the best total. Pairs below ``minimum`` are never used or weighed."""
    if score.size == 0:
        return []
    usable = np.where(score >= minimum, score, 0.0)
    rows, cols = linear_sum_assignment(-usable)
    pairs = zip(rows.tolist(), cols.tolist(), strict=True)
    return [(r, c) for r, c in pairs if score[r, c] >= minimum]


def overlap_s(a: Json, b: Json) -> float:
    return float(max(0.0, min(a["endS"], b["endS"]) - max(a["startS"], b["startS"])))
