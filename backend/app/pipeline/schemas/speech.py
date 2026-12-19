"""``SpeechNormalizationOutput`` (docs/MODEL_STRATEGY.md §3.1) and the ``speech_normalized.json`` artifact.

The model's output models follow §3.1 field for field. On the wire they use camelCase like the contract
(``utteranceId``, ``numeralParsed``), and ``Correction.from_`` is ``from``. ``extra="forbid"`` gives
``additionalProperties: false`` on every object, which structured outputs require; there are no numeric or
length constraints, which structured outputs do not support.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.pipeline.schemas.base import SchemaModel as SchemaModel

MentionKind = Literal["ingredient", "quantity", "action", "cue", "time"]


# --- what the model returns ----------------------------------------------------------------------

class Correction(SchemaModel):
    from_: str = Field(alias="from")
    to: str
    reason: str
    lexicon_id: str


class Mention(SchemaModel):
    span: str                         # substring of text_original
    kind: MentionKind
    lexicon_id: str | None
    numeral_parsed: float | None      # e.g. 0.5 for "aadha"
    unit_parsed: str | None           # "g", "tbsp", "spoonful"...


class UtteranceNormalization(SchemaModel):
    utterance_id: str
    text_original: str                # must equal stored text exactly
    text_corrected: str | None
    corrections: list[Correction]
    translation_en: str
    mentions: list[Mention]


class SpeechNormalizationOutput(SchemaModel):
    items: list[UtteranceNormalization]


# --- what speech_normalize stores (after the code checks) ----------------------------------------

ItemStatus = Literal["ok", "text_mismatch", "missing", "not_analyzed"]


class CheckedMention(Mention):
    conflict: bool = False            # numerals.py disagrees: this mention cannot support an `observed` quantity


class NormalizedUtterance(SchemaModel):
    utterance_id: str
    status: ItemStatus
    corrections: list[Correction]     # accepted corrections only
    mentions: list[CheckedMention]
    flags: list[str]                  # why something the model returned was rejected or changed


class SpeechNormalized(SchemaModel):
    job_id: str
    prompt_version: str
    lexicon_version: int
    asr_correction: bool
    transcript: dict[str, Any]        # the contract Transcript with textCorrected / translationEn filled in
    items: list[NormalizedUtterance]
