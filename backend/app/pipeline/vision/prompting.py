"""The vision prompts' evidence (docs/AI_PIPELINE.md §3): what each call is told, as data inside
``<evidence>``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from backend.app.pipeline.lexicon.loader import Lexicon
from backend.app.pipeline.prompts import evidence_json, load_prompt
from backend.app.pipeline.schemas.vision import Mode, VObs
from backend.app.pipeline.vision.windows import Window, frame_caption


def speech_for(window: Window, utterances: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The utterances in the window, as the model sees them: the original text and its
    translation."""
    return [
        {
            "utteranceId": uid,
            "startS": u["startS"],
            "endS": u["endS"],
            "textOriginal": u["textOriginal"],
            "translationEn": u.get("translationEn"),
        }
        for uid in window.utterance_ids
        if (u := utterances.get(uid))
    ]


def candidate_list(ids: Sequence[str], lexicon: Lexicon) -> list[dict[str, str]]:
    return [{"lexiconId": i, "term": e.en} for i in ids if (e := lexicon.get(i)) is not None]


def build_prompt(
    mode: Mode,
    window: Window,
    speech: list[dict[str, Any]],
    candidates: list[dict[str, str]],
    described: Sequence[VObs] = (),
) -> tuple[str, str]:
    """(system, user) for one call. Each image is sent right after the ``frame_caption`` of its
    frame."""
    evidence: dict[str, Any] = {
        "windowId": window.id,
        "frames": [{"frameId": f.id, "caption": frame_caption(f.id, f.t_s)} for f in window.frames],
        "speech": speech,
        "candidates": candidates,
    }
    if mode == "classify":
        evidence["described"] = [
            {
                "index": i,
                "label": o.label,
                "description": o.description,
                "frameIds": o.frame_ids,
                "confidence": o.confidence,
            }
            for i, o in enumerate(described)
            if o.kind == "ingredient"
        ]
    return load_prompt(f"vision_{mode}").render(evidence=evidence_json(evidence))
