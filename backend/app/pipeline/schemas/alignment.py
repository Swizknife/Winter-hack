"""Alignment schemas: the contract's ``Evidence``, ``AlignedEvent`` and ``EvidenceBundle`` (INTEGRATION_CONTRACT §5.3),
and ``alignment.json``, which is M3-internal (the scoring behind the events, for the evaluation harness).

The bundle's transcript, frames and observations are the artifacts of the earlier stages, copied in as they are.
"""

from __future__ import annotations

from typing import Any, Literal

from app.pipeline.schemas.base import SchemaModel

EvidenceKind = Literal["speech", "frame", "visual_observation"]
Provenance = Literal["spoken", "visual", "spoken_and_visual", "user"]
AlignMode = Literal["hybrid", "temporal"]


class Evidence(SchemaModel):
    id: str                            # e-0042, assigned by code
    kind: EvidenceKind
    start_s: float
    end_s: float
    utterance_id: str | None
    frame_id: str | None
    observation_id: str | None
    text_original: str | None          # copied from the utterance for speech evidence
    translation_en: str | None
    observation: str | None            # copied from the observation's description
    confidence: float | None
    provenance: Provenance


class AlignedEvent(SchemaModel):
    id: str                            # ev-0003
    start_s: float
    end_s: float
    utterance_ids: list[str]
    observation_ids: list[str]
    evidence_ids: list[str]
    provenance: Provenance
    alignment_score: float             # the score of the matched pair; 0 when the event has none


class EvidenceBundle(SchemaModel):
    job_id: str
    transcript: dict[str, Any]
    frames: list[dict[str, Any]]
    observations: list[dict[str, Any]]
    evidence: list[Evidence]
    alignment: list[AlignedEvent]


class Components(SchemaModel):
    temporal: float
    text_text: float
    cross_modal: float
    lexicon: float


class PairScore(SchemaModel):
    utterance_id: str
    observation_id: str
    components: Components
    score: float
    matched: bool
    ingredient_conflict: bool          # speech and picture name different ingredients (see alignment/score.py)


class WeightsRecord(SchemaModel):
    version: int
    w_t: float
    w_s: float
    w_x: float
    w_l: float


class Alignment(SchemaModel):
    job_id: str
    mode: AlignMode
    pad_s: float
    min_score: float
    weights: WeightsRecord
    pairs: list[PairScore]             # every candidate pair, whether or not it was matched
    events: list[AlignedEvent]
    companions: list[str]                  # observations that joined a pair because the cook named the ingredient
    utterances_without_event: list[str]    # unmatched and with no cooking content, so not evidence
    observations_without_event: list[str]  # context (a utensil, a texture…) that no event could take
