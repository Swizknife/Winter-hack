"""The alignment weights (docs/AI_PIPELINE.md §2.7): versioned in ``weights.json``, tuned on the dev
split only, and
changed only with an A/B eval report (EVALUATION.md)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("weights.json")


@dataclass(frozen=True)
class Weights:
    version: int
    w_t: float  # temporal
    w_s: float  # text to text
    w_x: float  # text to image (cross-modal)
    w_l: float  # lexicon match

    def __post_init__(self) -> None:
        values = (self.w_t, self.w_s, self.w_x, self.w_l)
        if not all(math.isfinite(v) and v >= 0 for v in values) or not math.isclose(
            sum(values), 1.0, abs_tol=1e-6
        ):
            raise ValueError("alignment weights must be non-negative and sum to 1")


def load_weights(path: Path = DEFAULT_PATH) -> Weights:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Weights(
        version=int(data["version"]),
        w_t=float(data["w_t"]),
        w_s=float(data["w_s"]),
        w_x=float(data["w_x"]),
        w_l=float(data["w_l"]),
    )
