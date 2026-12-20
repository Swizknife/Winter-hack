"""JSON export: recipe + the evidence it cites (no URLs) + a provenance legend (API.md §2.12)."""

from __future__ import annotations

import json
from typing import Any

from backend.app.contracts.models import Evidence, Recipe

PROVENANCE_LEGEND: dict[str, Any] = {
    "quantityStatus": {
        "observed": "An exact amount the cook said or that was printed on a label.",
        "estimated": "An approximate amount (a spoonful, a pinch), never made exact.",
        "confirmed": "An amount you confirmed or entered yourself.",
        "unknown": "The amount was not said or shown.",
    },
    "provenance": {
        "spoken": "From what the cook said.",
        "visual": "From what the video showed.",
        "spoken_and_visual": "Said and shown.",
        "user": "Added or corrected by you.",
    },
    "timestamps": "Seconds from the start of the video.",
}


def export_json(recipe: Recipe, evidence: list[Evidence]) -> bytes:
    doc: dict[str, Any] = {
        "recipe": recipe.model_dump(by_alias=True, mode="json"),
        "evidence": [e.model_dump(by_alias=True, mode="json") for e in evidence],
        "provenanceLegend": PROVENANCE_LEGEND,
    }
    return json.dumps(doc, ensure_ascii=False, indent=2).encode()
