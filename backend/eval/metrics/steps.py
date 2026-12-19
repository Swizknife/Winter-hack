"""Step coverage, order and timing over semantically matched steps."""

from __future__ import annotations

from scipy.stats import kendalltau

from backend.eval.metrics.common import Embed, Json, best_pairs, cosines, overlap_s, ratio


def match_steps(label: Json, recipe: Json, embed: Embed, tau: float) -> dict[int, int]:
    """Index in the recipe → index in the label."""
    predicted = [s["instructionEn"] for s in recipe["steps"]]
    return dict(best_pairs(cosines(predicted, [s["text"] for s in label["steps"]], embed), tau))


def step_metrics(label: Json, recipe: Json, pairs: dict[int, int]) -> Json:
    matched = [(recipe["steps"][p], label["steps"][e]) for p, e in sorted(pairs.items())]
    order = None
    if len(matched) > 1:
        order = float(
            kendalltau([p["order"] for p, _ in matched], [e["order"] for _, e in matched])[0]
        )
    ious = [
        overlap_s(p, e) / max(max(p["endS"], e["endS"]) - min(p["startS"], e["startS"]), 1e-9)
        for p, e in matched
    ]
    late = [abs(p["startS"] - e["startS"]) for p, e in matched]
    return {
        "step_coverage": ratio(len(pairs), len(label["steps"])),
        "step_order_tau": order,
        "step_iou": ratio(sum(ious), len(ious)),
        "step_start_mae_s": ratio(sum(late), len(late)),
    }
