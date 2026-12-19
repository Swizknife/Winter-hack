"""The ``VisionModel`` port (INTEGRATION_CONTRACT §8.1). Replaced by the Protocol in M2's contracts/ports.py when it
exists. The Bedrock adapter (vision/bedrock_vision.py) waits for the G1 model spike; ``fakes/vision.py`` replays the
recorded responses until then."""

from __future__ import annotations

from typing import Protocol

from app.pipeline.schemas.vision import VisionWindowInput, VisionWindowOutput


class VisionRefused(Exception):
    """The model declined to answer (``stop_reason: "refusal"``). The window becomes ``not_analyzed``."""


class VisionModel(Protocol):
    def analyze_window(self, window: VisionWindowInput) -> VisionWindowOutput: ...
