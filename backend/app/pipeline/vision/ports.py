"""The ``VisionModel`` port, typed. The contract's version (contracts/ports.py) has ``Any`` for the
window types, because they live here; this one has the same method, so whatever fits it fits the
contract too.

The Bedrock adapter (vision/bedrock_vision.py) waits for the G1 model spike; ``fakes/vision.py``
replays
the recorded responses until then.
"""

from __future__ import annotations

from typing import Protocol

from backend.app.pipeline.schemas.vision import VisionWindowInput, VisionWindowOutput


class VisionRefused(Exception):
    """The model declined to answer (``stop_reason: "refusal"``). The window becomes
    ``not_analyzed``."""


class VisionModel(Protocol):
    def analyze_window(self, window: VisionWindowInput) -> VisionWindowOutput: ...
