"""Small builders shared by the alignment tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from backend.app.pipeline.alignment.align import Scored
from backend.app.pipeline.alignment.score import Parts, Seen, Speech
from backend.app.pipeline.fakes.store import MemoryStore
from backend.app.pipeline.keys import frames_key, observations_key
from backend.app.pipeline.speech.normalize_llm import speech_normalized_key

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"


def fid(t: float) -> str:
    return f"f-{round(t * 1000):06d}"


def frame(t: float, sharpness: float = 100.0) -> dict[str, Any]:
    return {
        "id": fid(t),
        "tS": t,
        "s3Key": f"jobs/{JOB}/frames/{fid(t)}.jpg",
        "width": 768,
        "height": 432,
        "sampling": "coarse",
        "sharpness": sharpness,
    }


def utt(
    uid: str,
    start: float,
    end: float,
    text: str = "Add the ghee.",
    translation: str | None = "Add the ghee.",
    confidence: float | None = 0.9,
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
        "confidence": confidence,
        "lowConfidenceSpans": [],
    }


def obs(
    oid: str,
    start: float,
    end: float | None = None,
    kind: str = "action",
    label: str = "stir",
    lexicon_id: str | None = None,
    description: str | None = None,
    confidence: float = 0.9,
    frames: Sequence[float] | None = None,
) -> dict[str, Any]:
    end = start if end is None else end
    return {
        "id": oid,
        "frameIds": [fid(t) for t in (frames if frames is not None else [start])],
        "startS": start,
        "endS": end,
        "kind": kind,
        "label": label,
        "lexiconId": lexicon_id,
        "description": description or f"The cook does {label}.",
        "confidence": confidence,
        "uncertainty": None,
    }


def make_store(
    utterances: Sequence[Mapping[str, Any]],
    observations: Sequence[Mapping[str, Any]],
    mentions: Mapping[str, Sequence[tuple[str, str | None]]] | None = None,
    *,
    sharpness: Mapping[float, float] | None = None,
    status: Mapping[str, str] | None = None,
) -> MemoryStore:
    """A store holding what ``align`` reads. Utterances missing from ``mentions`` get one action
    mention."""
    store = MemoryStore()
    items = []
    for u in utterances:
        found = (mentions or {}).get(u["id"], [("action", None)])
        items.append(
            {
                "utteranceId": u["id"],
                "status": (status or {}).get(u["id"], "ok"),
                "corrections": [],
                "flags": [],
                "mentions": [
                    {
                        "span": "x",
                        "kind": kind,
                        "lexiconId": lexicon_id,
                        "numeralParsed": None,
                        "unitParsed": None,
                        "conflict": False,
                    }
                    for kind, lexicon_id in found
                ],
            }
        )
    store.put_json(
        speech_normalized_key(JOB),
        {
            "jobId": JOB,
            "promptVersion": "v1",
            "lexiconVersion": 1,
            "asrCorrection": True,
            "transcript": {
                "jobId": JOB,
                "source": "fixture",
                "utterances": [dict(u) for u in utterances],
            },
            "items": items,
        },
    )
    times = {float(fr[2:]) / 1000 for o in observations for fr in o["frameIds"]}
    store.put_json(
        frames_key(JOB), [frame(t, (sharpness or {}).get(t, 100.0)) for t in sorted(times)]
    )
    store.put_json(observations_key(JOB), [dict(o) for o in observations])
    return store


def sp(
    uid: str,
    start: float,
    end: float,
    *,
    lexicon: Sequence[str] = (),
    content: bool = True,
    text: str = "text",
) -> Speech:
    return Speech(
        id=uid,
        start_s=start,
        end_s=end,
        text=text,
        lexicon_ids=frozenset(lexicon),
        has_content=content,
        confidence=0.9,
        text_original=text,
        translation_en=text,
    )


def sn(
    oid: str,
    start: float,
    end: float | None = None,
    *,
    kind: str = "action",
    lexicon: str | None = None,
    frame_t: float | None = None,
) -> Seen:
    t = start if frame_t is None else frame_t
    return Seen(
        id=oid,
        start_s=start,
        end_s=start if end is None else end,
        kind=kind,
        lexicon_id=lexicon,
        description=f"{oid} description",
        confidence=0.9,
        frame_id=fid(t),
        frame_key=f"jobs/{JOB}/frames/{fid(t)}.jpg",
        frame_t_s=t,
    )


def scored(u: Speech, o: Seen, score: float) -> Scored:
    same = 1.0 if o.lexicon_id is not None and o.lexicon_id in u.lexicon_ids else 0.0
    return Scored(u, o, Parts(score, 0.0, 0.0, same), score)
