"""Vision schemas: the model's output (docs/MODEL_STRATEGY.md §3.2), the port's input, and the two artifacts.

``VisionWindowOutput`` follows §3.2 field for field (camelCase on the wire like the contract; snake_case is also
accepted, which is how the recorded fixture responses are written). It serves both passes: pass 1 describes, and
pass 2 returns the same shape with ``lexiconId``, ``alternatives`` and a calibrated ``confidence`` filled in, so the
``VisionModel`` port keeps the single ``analyze_window`` method of INTEGRATION_CONTRACT §8.1.
``extra="forbid"`` gives structured outputs their ``additionalProperties: false``; ranges (a confidence in [0, 1])
cannot be expressed there, so code checks them (vision/checks.py).

``observations.json`` is ``VisualObservation[]`` exactly as the contract has it (§5.2). ``vision_windows.json`` is
M3-internal: what became of each window, and the per-window extras.
"""

from __future__ import annotations

from typing import Literal

from app.pipeline.schemas.base import SchemaModel

ObservationKind = Literal["ingredient", "utensil", "action", "texture", "color", "label_text", "transition"]
Verb = Literal["add", "pour", "stir", "fry", "mix", "grate", "chop", "boil", "simmer", "mash", "garnish", "other"]
Mode = Literal["describe", "classify"]
WindowKind = Literal["speech", "visual_only"]
WindowStatus = Literal["analyzed", "not_analyzed", "no_visual_evidence", "ambiguous"]


# --- what the model returns ----------------------------------------------------------------------

class VObs(SchemaModel):
    kind: ObservationKind
    label: str
    lexicon_id: str | None
    description: str
    frame_ids: list[str]
    confidence: float
    uncertainty: str | None
    alternatives: list[str] = []


class VAction(SchemaModel):
    verb: Verb
    object_lexicon_id: str | None
    start_frame_id: str
    end_frame_id: str
    description: str


class VisibleLabel(SchemaModel):
    text: str
    frame_id: str


class VisionWindowOutput(SchemaModel):
    window_id: str
    frame_ids: list[str]              # ⊆ the input frames
    observations: list[VObs]
    actions: list[VAction]
    textures: list[str]
    colors: list[str]
    visible_labels: list[VisibleLabel]
    not_observable: list[str]         # e.g. ["exact weight", "temperature", "smell"]


# --- what the port receives ----------------------------------------------------------------------

class WindowFrame(SchemaModel):
    frame_id: str
    t_s: float
    s3_key: str                       # a key, never a URL; the adapter reads the image from the store


class VisionWindowInput(SchemaModel):
    """One model call. ``system`` and ``user`` are the rendered prompt (speech and candidates sit inside the
    ``<evidence>`` block); the adapter attaches ``frames`` as images, each preceded by its caption."""

    window_id: str
    mode: Mode
    frames: list[WindowFrame]
    system: str
    user: str


# --- what the stage stores -----------------------------------------------------------------------

class VisualObservationRecord(SchemaModel):
    """INTEGRATION_CONTRACT §5.2 ``VisualObservation``."""

    id: str                           # v-0012, assigned by code
    frame_ids: list[str]
    start_s: float                    # from the decoded frame times, never from the model
    end_s: float
    kind: ObservationKind
    label: str
    lexicon_id: str | None
    description: str
    confidence: float
    uncertainty: str | None


class Candidate(SchemaModel):
    """One of the answers that repeated looks gave for the top ingredient of an ambiguous window."""

    lexicon_id: str | None
    label: str
    votes: int


class Ambiguity(SchemaModel):
    at_s: float
    candidates: list[Candidate]
    alternatives: list[str]           # lexicon ids the model offered as other possibilities


class WindowRecord(SchemaModel):
    window_id: str
    start_s: float
    end_s: float
    kind: WindowKind
    utterance_ids: list[str]
    frame_ids: list[str]              # the frames the model was shown
    widened: bool
    status: WindowStatus
    flags: list[str]
    observation_ids: list[str]
    actions: list[VAction]
    textures: list[str]
    colors: list[str]
    visible_labels: list[VisibleLabel]
    not_observable: list[str]
    ambiguity: Ambiguity | None


class VisionWindows(SchemaModel):
    job_id: str
    prompt_version: str
    two_pass: bool
    strip: bool
    windows: list[WindowRecord]
