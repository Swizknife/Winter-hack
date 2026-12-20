"""Ingredient precision, recall and F1: same lexicon ID, then embedding, then the judge for
borderline pairs."""

from __future__ import annotations

from collections.abc import Callable

from backend.app.pipeline.lexicon.loader import Lexicon
from backend.eval.metrics.common import Embed, Json, best_pairs, cosines, f1, ratio

BORDER = 0.05
TieBreak = Callable[[str, str], bool]


def match_ingredients(
    label: Json, recipe: Json, lexicon: Lexicon, embed: Embed, tau: float, judge: TieBreak | None
) -> dict[int, int]:
    """Index in the recipe → index in the label."""
    predicted, expected = recipe["ingredients"], label["ingredients"]
    pairs: dict[int, int] = {}
    for p, i in enumerate(predicted):
        free = (
            e
            for e, x in enumerate(expected)
            if e not in pairs.values() and x["lexiconId"] == i["lexiconId"]
        )
        if (hit := next(free, None)) is not None:
            pairs[p] = hit
    left_p = [p for p in range(len(predicted)) if p not in pairs]
    left_e = [e for e in range(len(expected)) if e not in pairs.values()]
    names_p = [predicted[p]["name"] for p in left_p]
    entries = [lexicon.get(expected[e]["lexiconId"]) for e in left_e]
    names_e = [
        x.en if x else expected[e]["lexiconId"].replace("_", " ")
        for x, e in zip(entries, left_e, strict=True)
    ]
    score = cosines(names_p, names_e, embed)
    for r, c in best_pairs(score, tau - BORDER if judge else tau):
        if score[r, c] >= tau or (judge is not None and judge(names_p[r], names_e[c])):
            pairs[left_p[r]] = left_e[c]
    return pairs


def ingredient_metrics(label: Json, recipe: Json, pairs: dict[int, int]) -> Json:
    precision = ratio(len(pairs), len(recipe["ingredients"]))
    recall = ratio(len(pairs), len(label["ingredients"]))
    if recall is not None and precision is None:
        precision = 0.0  # nothing was predicted although something was expected
    return {
        "ingredient_precision": precision,
        "ingredient_recall": recall,
        "ingredient_f1": f1(precision, recall),
    }
