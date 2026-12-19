"""FakeVision: replays the recorded ``VisionWindowOutput``s of the gajar ka halwa fixtures. No
model, no network."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from backend.app.pipeline.schemas.vision import VisionWindowInput, VisionWindowOutput

FIXTURE_DIR = (
    Path(__file__).resolve().parents[4]
    / "contracts"
    / "fixtures"
    / "gajar_ka_halwa"
    / "vision_responses"
)

Responder = Callable[[VisionWindowInput], VisionWindowOutput]


class FakeVision:
    """Implements the ``VisionModel`` port.

    Without a ``responder`` it answers like a model that saw the frames of the window: each recorded
    observation (and action and label) that cites at least one of the window's frames is returned,
    with its frames cut to the ones the window shows. The recorded windows do not have to match the
    windows the stage builds. ``calls`` keeps every
    request, for tests.
    """

    def __init__(self, responder: Responder | None = None, directory: Path = FIXTURE_DIR) -> None:
        self._responder = responder
        self._recorded = (
            [
                VisionWindowOutput.model_validate(json.loads(p.read_text(encoding="utf-8")))
                for p in sorted(directory.glob("w-*.json"))
            ]
            if responder is None
            else []
        )
        self.calls: list[VisionWindowInput] = []

    def analyze_window(self, window: VisionWindowInput) -> VisionWindowOutput:
        self.calls.append(window)
        if self._responder is not None:
            return self._responder(window)
        shown = {f.frame_id for f in window.frames}
        out = VisionWindowOutput(
            window_id=window.window_id,
            frame_ids=[f.frame_id for f in window.frames],
            observations=[],
            actions=[],
            textures=[],
            colors=[],
            visible_labels=[],
            not_observable=[],
        )
        for rec in self._recorded:
            for o in rec.observations:
                if shown & set(o.frame_ids):
                    out.observations.append(
                        o.model_copy(update={"frame_ids": [f for f in o.frame_ids if f in shown]})
                    )
            out.actions += [
                a for a in rec.actions if a.start_frame_id in shown and a.end_frame_id in shown
            ]
            out.textures += [
                t for t in rec.textures if t not in out.textures and shown & set(rec.frame_ids)
            ]
            out.colors += [
                c for c in rec.colors if c not in out.colors and shown & set(rec.frame_ids)
            ]
            out.visible_labels += [v for v in rec.visible_labels if v.frame_id in shown]
            out.not_observable += [n for n in rec.not_observable if n not in out.not_observable]
        return out
