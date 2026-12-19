"""Small builders shared by the vision tests: frames, utterances, a store, and model answers."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from backend.app.pipeline.fakes.store import MemoryStore
from backend.app.pipeline.keys import frames_key
from backend.app.pipeline.schemas.vision import (
    VAction,
    VisibleLabel,
    VisionWindowInput,
    VisionWindowOutput,
    VObs,
)
from backend.app.pipeline.speech.normalize_llm import speech_normalized_key

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"


def fid(t: float) -> str:
    return f"f-{round(t * 1000):06d}"


def frame(t: float, sampling: str = "coarse", sharpness: float = 100.0) -> dict[str, Any]:
    return {
        "id": fid(t),
        "tS": t,
        "s3Key": f"jobs/{JOB}/frames/{fid(t)}.jpg",
        "width": 768,
        "height": 432,
        "sampling": sampling,
        "sharpness": sharpness,
    }


def utterance(
    uid: str,
    start: float,
    end: float,
    text: str = "थोड़ा सा घी डाल दो",
    translation: str | None = "Add a little ghee.",
) -> dict[str, Any]:
    return {
        "id": uid,
        "startS": start,
        "endS": end,
        "textOriginal": text,
        "textCorrected": None,
        "translationEn": translation,
        "languageCodes": ["hi-IN"],
        "words": [],
        "confidence": 0.9,
        "lowConfidenceSpans": [],
    }


def make_store(
    utterances: Sequence[Mapping[str, Any]],
    frames: Sequence[Mapping[str, Any]],
    mentions: Mapping[str, Sequence[str]] | None = None,
) -> MemoryStore:
    """A store holding speech_normalized.json and frames.json. ``mentions``: utterance id →
    ingredient lexicon ids."""
    store = MemoryStore()
    items = [
        {
            "utteranceId": u["id"],
            "status": "ok",
            "corrections": [],
            "flags": [],
            "mentions": [
                {
                    "span": i,
                    "kind": "ingredient",
                    "lexiconId": i,
                    "numeralParsed": None,
                    "unitParsed": None,
                    "conflict": False,
                }
                for i in (mentions or {}).get(u["id"], [])
            ],
        }
        for u in utterances
    ]
    store.put_json(
        speech_normalized_key(JOB),
        {
            "jobId": JOB,
            "promptVersion": "v1",
            "lexiconVersion": 1,
            "asrCorrection": True,
            "transcript": {"jobId": JOB, "source": "fixture", "utterances": list(utterances)},
            "items": items,
        },
    )
    store.put_json(frames_key(JOB), list(frames))
    return store


def vobs(
    label: str = "ghee",
    *,
    kind: str = "ingredient",
    lexicon_id: str | None = "ghee",
    frames: Iterable[str] = (),
    confidence: float = 0.9,
    description: str | None = None,
    uncertainty: str | None = None,
    alternatives: Sequence[str] = (),
) -> VObs:
    return VObs.model_validate(
        {
            "kind": kind,
            "label": label,
            "lexicon_id": lexicon_id,
            "description": description or f"{label} is visible.",
            "frame_ids": list(frames),
            "confidence": confidence,
            "uncertainty": uncertainty,
            "alternatives": list(alternatives),
        }
    )


def reply(
    request: VisionWindowInput,
    *observations: VObs,
    actions: Sequence[VAction] = (),
    labels: Sequence[VisibleLabel] = (),
    window_id: str | None = None,
) -> VisionWindowOutput:
    return VisionWindowOutput(
        window_id=window_id or request.window_id,
        frame_ids=[f.frame_id for f in request.frames],
        observations=list(observations),
        actions=list(actions),
        textures=[],
        colors=[],
        visible_labels=list(labels),
        not_observable=["exact weight"],
    )


def first_frame(request: VisionWindowInput) -> str:
    return request.frames[0].frame_id


Responder = Callable[[VisionWindowInput], VisionWindowOutput]
