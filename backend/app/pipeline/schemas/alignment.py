"""``alignment.json``: the scoring behind the events, for the evaluation harness (M3-internal).

``Evidence``, ``AlignedEvent`` and ``EvidenceBundle`` come from the contract (INTEGRATION_CONTRACT
§5.3).
"""

from __future__ import annotations

from typing import Literal

from backend.app.contracts.models import AlignedEvent
from backend.app.pipeline.schemas.base import SchemaModel

AlignMode = Literal["hybrid", "temporal"]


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
    ingredient_conflict: (
        bool  # speech and picture name different ingredients (see alignment/score.py)
    )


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
    pairs: list[PairScore]  # every candidate pair, whether or not it was matched
    events: list[AlignedEvent]
    companions: list[str]  # observations that joined a pair because the cook named the ingredient
    utterances_without_event: list[str]  # unmatched and with no cooking content, so not evidence
    observations_without_event: list[
        str
    ]  # context (a utensil, a texture…) that no event could take
