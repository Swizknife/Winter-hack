"""What a job cost, from the numbers in its ``metrics.json`` (docs/COST_MODEL.md).

``python -m backend.eval.cost metrics.json`` prints it per stage, for the audit of the cost per
video. The prices are the planning prices of COST_MODEL.md §1, most of them marked "verify" there,
so this is an estimate of the bill and not the bill.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.pipeline.usage import Usage


@dataclass(frozen=True)
class Price:
    """USD per 1M tokens."""

    tokens_in: float
    tokens_out: float
    cache_read: float
    cache_write: float

    def of(self, usage: Usage) -> float:
        return (
            usage.tokens_in * self.tokens_in
            + usage.tokens_out * self.tokens_out
            + usage.cache_read * self.cache_read
            + usage.cache_write * self.cache_write
        ) / 1e6


OPUS = Price(4.40, 22.00, 0.22, 5.50)  # Claude Opus 5.5, a regional ("us.") model ID
FABLE = Price(8.00, 40.00, 0.20, 10.00)  # Claude Fable 5.2, the escalation model
TRANSCRIBE_PER_MIN = 0.024
NOVA_PER_IMAGE = 0.0001
NOVA_PER_M_TEXT_TOKENS = 0.135
TOKENS_PER_TEXT = 40  # a sentence; the embedding API reports no token count
PARTS = ("transcribe", "models", "escalation", "embeddings")


def _usage(stage: Mapping[str, float], prefix: str = "") -> Usage:
    names = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")
    return Usage(*(int(stage.get(prefix + n, 0)) for n in names))


def stage_cost(name: str, stage: Mapping[str, float], audio_s: float) -> dict[str, float]:
    """USD by part for one stage."""
    texts = stage.get("texts_embedded", 0.0) * TOKENS_PER_TEXT * NOVA_PER_M_TEXT_TOKENS / 1e6
    return {
        "transcribe": audio_s / 60 * TRANSCRIBE_PER_MIN if name == "transcribe" else 0.0,
        "models": OPUS.of(_usage(stage)),
        "escalation": FABLE.of(_usage(stage, "escalation_")),
        "embeddings": texts + stage.get("images_embedded", 0.0) * NOVA_PER_IMAGE,
    }


def job_cost(metrics: Mapping[str, Any]) -> dict[str, dict[str, float]] | None:
    """Stage → part → USD, or None when no model reported its tokens: a replay did not cost
    nothing, its cost is unknown."""
    stages: Mapping[str, Mapping[str, float]] = metrics.get("stages", {})
    if not any("tokens_in" in s or "escalation_tokens_in" in s for s in stages.values()):
        return None
    prepared = stages.get("normalize", {})
    audio_s = 0.0 if prepared.get("no_audio") else prepared.get("duration_s", 0.0)
    return {name: stage_cost(name, s, audio_s) for name, s in stages.items()}


def total_usd(metrics: Mapping[str, Any]) -> float | None:
    cost = job_cost(metrics)
    return None if cost is None else sum(sum(parts.values()) for parts in cost.values())


def table(cost: Mapping[str, Mapping[str, float]]) -> str:
    """The audit as a Markdown table, in USD."""
    lines = [f"| Stage | {' | '.join(PARTS)} | total |", "|---" * (len(PARTS) + 2) + "|"]
    sums = dict.fromkeys(PARTS, 0.0)
    for name, parts in cost.items():
        cells = " | ".join(f"{parts[p]:.4f}" for p in PARTS)
        lines.append(f"| {name} | {cells} | {sum(parts.values()):.4f} |")
        sums = {p: sums[p] + parts[p] for p in PARTS}
    cells = " | ".join(f"{sums[p]:.4f}" for p in PARTS)
    lines.append(f"| **all** | {cells} | **{sum(sums.values()):.4f}** |")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cost", description="The cost of a job, per stage.")
    parser.add_argument("metrics", type=Path, nargs="+", help="a job's metrics.json")
    for path in parser.parse_args(argv).metrics:
        cost = job_cost(json.loads(path.read_text(encoding="utf-8")))
        if cost is None:
            print(f"{path.name}: no tokens were reported (a replay?)", file=sys.stderr)
            return 2
        print(table(cost))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
