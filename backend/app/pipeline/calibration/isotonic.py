"""Calibrated confidence (docs/MODEL_STRATEGY.md §4 row 9, CALIBRATION): how often an answer given
with this confidence is really right.

A curve is fitted per signal on the labelled **dev** videos, by ``python -m
backend.eval.fit_calibration``, and stored in ``models/<signal>.json``. It is isotonic: a higher
confidence never becomes a lower one, so the order of answers stays and only the thresholds start to
mean something. There is no curve until there are labels, and then CALIBRATION=true stops the worker
at the start instead of pretending.

Signals: ``vision``, the confidence of an ingredient seen in a picture.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

MODELS = Path(__file__).resolve().parent / "models"
SIGNALS = ("vision",)


@dataclass(frozen=True)
class Curve:
    """Straight lines between the points (``x`` rising, ``y`` never falling), flat outside them.
    The other fields say what it was fitted on."""

    signal: str
    x: tuple[float, ...]
    y: tuple[float, ...]
    model_id: str
    prompt_version: str
    samples: int
    videos: int

    def __post_init__(self) -> None:
        rising = all(a < b for a, b in zip(self.x, self.x[1:], strict=False))
        steady = all(a <= b for a, b in zip(self.y, self.y[1:], strict=False))
        inside = all(0 <= v <= 1 for v in (*self.x, *self.y))
        if not (self.x and len(self.x) == len(self.y) and rising and steady and inside):
            raise ValueError(f"not a calibration curve: {self.signal}")

    def __call__(self, confidence: float) -> float:
        i = bisect_right(self.x, confidence)
        if i == 0:
            return self.y[0]
        if i == len(self.x):
            return self.y[-1]
        x0, x1, y0, y1 = self.x[i - 1], self.x[i], self.y[i - 1], self.y[i]
        return round(y0 + (y1 - y0) * (confidence - x0) / (x1 - x0), 4)


def fit(samples: Sequence[tuple[float, bool]]) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """The isotonic least-squares fit of (confidence, was it right), by pooling neighbours that are
    in the wrong order. Returns the points of the curve."""
    if not samples:
        raise ValueError("nothing to fit")
    by_x: dict[float, list[bool]] = defaultdict(list)
    for confidence, right in samples:
        by_x[round(confidence, 4)].append(right)
    blocks: list[tuple[float, int, list[float]]] = []  # (mean, weight, the confidences in it)
    for x in sorted(by_x):
        mean, weight, xs = sum(by_x[x]) / len(by_x[x]), len(by_x[x]), [x]
        while blocks and blocks[-1][0] >= mean:
            m, w, before = blocks.pop()
            mean, weight, xs = (m * w + mean * weight) / (w + weight), w + weight, before + xs
        blocks.append((mean, weight, xs))
    points = {x: round(mean, 4) for mean, _, xs in blocks for x in dict.fromkeys((xs[0], xs[-1]))}
    return tuple(points), tuple(points.values())


def save(curve: Curve, folder: Path | None = None) -> Path:
    folder = folder or MODELS
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{curve.signal}.json"
    path.write_text(json.dumps(asdict(curve), indent=1) + "\n", encoding="utf-8")
    return path


def load(signal: str, folder: Path | None = None) -> Curve:
    """Raises ``FileNotFoundError`` when no curve was fitted yet, ``ValueError`` when the file is
    not one."""
    data = json.loads(((folder or MODELS) / f"{signal}.json").read_text(encoding="utf-8"))
    try:
        return Curve(**{**data, "x": tuple(data["x"]), "y": tuple(data["y"])})
    except (KeyError, TypeError) as exc:
        raise ValueError(f"not a calibration curve: {signal}") from exc
