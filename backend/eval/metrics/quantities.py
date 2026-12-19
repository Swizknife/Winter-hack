"""Quantity status, amounts, and the unsupported-exact guardrail.

The guardrail is checked here from the stored evidence, without the pipeline's own validator: a
bug there must not hide
itself. Only the number parser is shared.
"""

from __future__ import annotations

from collections import Counter

from backend.app.pipeline.speech.numerals import find_quantities
from backend.eval.metrics.common import Json, ratio

STANDARD = {"g", "kg", "ml", "l", "tsp", "tbsp", "cup", "piece"}
_BASE = {"g": ("g", 1.0), "kg": ("g", 1000.0), "ml": ("ml", 1.0), "l": ("ml", 1000.0)}


def same(a: float, unit_a: str | None, b: float, unit_b: str | None) -> bool:
    (ua, ka), (ub, kb) = (_BASE.get(u or "piece", (u or "piece", 1.0)) for u in (unit_a, unit_b))
    return ua == ub and abs(a * ka - b * kb) < 1e-6 * max(1.0, abs(a * ka))


def unsupported_exact(recipe: Json, bundle: Json) -> list[str]:
    """Ingredient IDs whose exact amount nothing supports."""
    evidence = {e["id"]: e for e in bundle["evidence"]}
    said = {u["id"]: u for u in bundle["transcript"]["utterances"]}
    seen = {o["id"]: o for o in bundle["observations"]}
    bad = []
    for i in recipe["ingredients"]:
        q = i["quantity"]
        if q["status"] == "confirmed" or (q["status"] != "observed" and q["unit"] not in STANDARD):
            continue
        texts: list[str] = []
        for e in (evidence[x] for x in q["evidenceIds"] if x in evidence):
            if e["utteranceId"] in said:
                u = said[e["utteranceId"]]
                texts += [u["textOriginal"], u.get("textCorrected") or ""]
            elif seen.get(e["observationId"], {}).get("kind") == "label_text":
                texts.append(seen[e["observationId"]]["description"])
        found = any(
            m.amount is not None
            and m.amount_max is None
            and m.kind == "quantity"
            and same(m.amount, m.unit, q["amount"], q["unit"])
            for t in texts
            for m in find_quantities(t)
            if q["amount"] is not None
        )
        if q["status"] != "observed" or not found:
            bad.append(i["id"])
    return bad


def quantity_metrics(label: Json, recipe: Json, bundle: Json, pairs: dict[int, int]) -> Json:
    matrix: Counter[str] = Counter()
    right = exact = exact_right = 0
    for p, e in pairs.items():
        got = recipe["ingredients"][p]["quantity"]
        want = label["ingredients"][e]["expectedQuantity"]
        matrix[f"{want['status']}->{got['status']}"] += 1
        right += got["status"] == want["status"]
        if want["status"] == got["status"] == "observed":
            exact += 1
            exact_right += same(got["amount"], got["unit"], want["amount"], want["unit"])
    bad = unsupported_exact(recipe, bundle)
    return {
        "status_accuracy": ratio(right, len(pairs)),
        "status_matrix": dict(sorted(matrix.items())),
        "amount_accuracy": ratio(exact_right, exact),
        "unsupported_exact_rate": ratio(len(bad), len(recipe["ingredients"])) or 0.0,
        "unsupported_exact_ids": bad,
    }
