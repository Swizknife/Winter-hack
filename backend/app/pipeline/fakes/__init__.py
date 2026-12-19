"""Fixture-replay fakes for ``PIPELINE_MODE=fixture`` and tests (docs/AI_PIPELINE.md §1)."""

from app.pipeline.fakes.ffmpeg import FakeFFmpeg, FakeFrame, FakeVideo
from app.pipeline.fakes.store import MemoryStore
from app.pipeline.fakes.text_model import FakeTextModel
from app.pipeline.fakes.transcriber import FakeTranscriber

__all__ = ["FakeFFmpeg", "FakeFrame", "FakeTextModel", "FakeTranscriber", "FakeVideo", "MemoryStore"]
