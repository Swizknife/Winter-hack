"""Did we ask the right questions? Matched by target and kind."""

from __future__ import annotations

from collections import Counter

from backend.eval.metrics.common import Json, f1, ratio


def clarification_metrics(label: Json, recipe: Json, step_pairs: dict[int, int]) -> Json:
    foods = {i["id"]: i["lexiconId"] or i["id"] for i in recipe["ingredients"]}
    steps = {
        recipe["steps"][p]["id"]: f"s{label['steps'][e]['order']}" for p, e in step_pairs.items()
    }
    asked: Counter[tuple[str, str]] = Counter()
    for c in recipe["clarifications"]:
        t = c["target"]
        name = {**foods, **steps}.get(t["id"], t["id"])
        asked[(f"{name}.{t['field']}", c["kind"])] += 1
    wanted = Counter((c["target"], c["kind"]) for c in label["clarificationsExpected"])
    hits = (asked & wanted).total()
    if not asked and not wanted:
        precision: float | None = 1.0  # nothing to ask, and nothing was asked
        recall: float | None = 1.0
    else:
        precision = ratio(hits, asked.total()) if asked else 0.0
        recall = ratio(hits, wanted.total()) if wanted else 0.0
    return {
        "clarification_precision": precision,
        "clarification_recall": recall,
        "clarification_f1": f1(precision, recall),
        "clarification_burden": float(asked.total()),
    }
