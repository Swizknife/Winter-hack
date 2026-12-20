"""Code checks on what the vision model returned (docs/AI_PIPELINE.md §2.6 "Post-checks", §0 rules 2
and 4).

The model may only cite frames it was shown, and may not put numbers on what a picture cannot show.
An observation that fails a check is dropped (never repaired by guessing); the reason is a flag, and
counts go to the metrics.
"""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass, field

from backend.app.pipeline.config import MEASURED_UNITS
from backend.app.pipeline.lexicon.loader import Lexicon
from backend.app.pipeline.schemas.vision import VAction, VisibleLabel, VisionWindowOutput, VObs
from backend.app.pipeline.speech.numerals import find_quantities

MAX_ALTERNATIVES = 3
NOT_MEASURABLE = "An amount seen on screen is not a measurement."


class BadOutput(Exception):
    """The answer cannot be used at all (it is for another window)."""


@dataclass
class Checked:
    observations: list[VObs] = field(default_factory=list)
    actions: list[VAction] = field(default_factory=list)
    visible_labels: list[VisibleLabel] = field(default_factory=list)
    textures: list[str] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    not_observable: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def _unique(items: Collection[str]) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        text = item.strip()
        if text:
            seen.setdefault(text, None)
    return list(seen)


def _measured(text: str) -> bool:
    return any(q.unit in MEASURED_UNITS and q.amount is not None for q in find_quantities(text))


def check_output(
    output: VisionWindowOutput,
    *,
    window_id: str,
    frame_ids: Collection[str],
    lexicon: Lexicon,
    allowed_lexicon_ids: Collection[str] | None = None,
) -> Checked:
    """``allowed_lexicon_ids``: when given (pass 2), an observation's ``lexiconId`` must be one of
    them."""
    if output.window_id != window_id:
        raise BadOutput("window_id_mismatch")
    shown = set(frame_ids)
    result = Checked()

    def lexicon_id(value: str | None) -> str | None:
        if value is None:
            return None
        if value not in lexicon:
            result.flags.append("lexicon_id_cleared:unknown")
            return None
        if allowed_lexicon_ids is not None and value not in allowed_lexicon_ids:
            result.flags.append("lexicon_id_cleared:not_a_candidate")
            return None
        return value

    if any(f not in shown for f in output.frame_ids):
        result.flags.append("frame_ids_trimmed")
    for o in output.observations:
        cited = list(dict.fromkeys(o.frame_ids))
        if not cited:
            result.flags.append("observation_dropped:no_frame_ids")
        elif any(f not in shown for f in cited):
            result.flags.append("observation_dropped:unknown_frame_id")
        elif not math.isfinite(o.confidence) or not 0.0 <= o.confidence <= 1.0:
            result.flags.append("observation_dropped:bad_confidence")
        elif not o.label.strip() or not o.description.strip():
            result.flags.append("observation_dropped:empty_text")
        else:
            uncertainty = o.uncertainty.strip() if o.uncertainty and o.uncertainty.strip() else None
            if o.kind != "label_text" and _measured(f"{o.label}. {o.description}"):
                result.flags.append("visual_measurement")
                uncertainty = f"{uncertainty} {NOT_MEASURABLE}" if uncertainty else NOT_MEASURABLE
            alternatives = [a for a in _unique(o.alternatives) if a in lexicon][:MAX_ALTERNATIVES]
            result.observations.append(
                o.model_copy(
                    update={
                        "frame_ids": cited,
                        "label": o.label.strip(),
                        "description": o.description.strip(),
                        "uncertainty": uncertainty,
                        "lexicon_id": lexicon_id(o.lexicon_id),
                        "alternatives": alternatives,
                    }
                )
            )
    for a in output.actions:
        if a.start_frame_id in shown and a.end_frame_id in shown:
            result.actions.append(
                a.model_copy(
                    update={
                        "object_lexicon_id": a.object_lexicon_id
                        if a.object_lexicon_id in lexicon
                        else None
                    }
                )
            )
        else:
            result.flags.append("action_dropped:unknown_frame_id")
    for label in output.visible_labels:
        if label.frame_id in shown and label.text.strip():
            result.visible_labels.append(label)
        else:
            result.flags.append("visible_label_dropped")
    result.textures = _unique(output.textures)
    result.colors = _unique(output.colors)
    result.not_observable = _unique(output.not_observable)
    return result
