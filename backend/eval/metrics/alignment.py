"""Are things cited at the right moment, and are silent actions kept as visual?

A labelled moment the recipe has no evidence for counts as wrong in the accuracy. It has no
distance, so it is not part
of the mean error, which is why ``alignment_missing`` is reported beside it.
"""

from __future__ import annotations

from backend.app.pipeline.lexicon.loader import Lexicon
from backend.eval.metrics.common import Json, ratio

WITHIN_S = 2.0


def alignment_metrics(
    label: Json, recipe: Json, bundle: Json, pairs: dict[int, int], lexicon: Lexicon
) -> Json:
    evidence = {e["id"]: e for e in bundle["evidence"]}
    observed = bundle["observations"]
    errors: list[float | None] = []

    def first(ids: list[str], speech: bool) -> float | None:
        times = [
            e["startS"] for i in ids if (e := evidence.get(i)) and (e["kind"] == "speech") == speech
        ]
        return min(times, default=None)

    by_label = {e: recipe["ingredients"][p] for p, e in pairs.items()}
    for n, want in enumerate(label["ingredients"]):
        for field, speech in (("spokenAtS", True), ("visibleAtS", False)):
            if field in want.get("evidence", {}):
                got = first(by_label[n]["evidenceIds"], speech) if n in by_label else None
                errors.append(None if got is None else abs(got - want["evidence"][field]))

    silent = kept = 0
    foods = {i["id"]: i["lexiconId"] for i in recipe["ingredients"]}
    for event in label["visualEvents"]:
        entry = lexicon.lookup(event["object"]) or lexicon.get(event["object"])
        food = entry.id if entry else None
        gaps = [
            max(0.0, o["startS"] - event["atS"], event["atS"] - o["endS"])
            for o in observed
            if food is None or o["lexiconId"] == food
        ]
        errors.append(min(gaps, default=None))
        if not event["spoken"]:
            silent += 1
            kept += any(
                s["provenance"] == "visual"
                and s["startS"] - WITHIN_S <= event["atS"] <= s["endS"] + WITHIN_S
                and (food is None or food in {foods.get(i) for i in s["ingredientIds"]})
                for s in recipe["steps"]
            )
    known = [e for e in errors if e is not None]
    return {
        "alignment_within_2s": ratio(sum(e <= WITHIN_S for e in known), len(errors)),
        "alignment_mae_s": ratio(sum(known), len(known)),
        "alignment_missing": float(len(errors) - len(known)),
        "visual_only_recall": ratio(kept, silent),
    }
