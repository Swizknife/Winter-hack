"""Fixture-replay fakes for ``PIPELINE_MODE=fixture`` and tests (docs/AI_PIPELINE.md §1)."""

from backend.app.pipeline.fakes.embedder import FakeEmbedder
from backend.app.pipeline.fakes.ffmpeg import FakeFFmpeg, FakeFrame, FakeVideo
from backend.app.pipeline.fakes.media import FixtureFrames
from backend.app.pipeline.fakes.repository import MemoryRecipes
from backend.app.pipeline.fakes.store import MemoryStore
from backend.app.pipeline.fakes.text_model import FakeTextModel
from backend.app.pipeline.fakes.transcriber import FakeTranscriber
from backend.app.pipeline.fakes.vision import FakeVision

__all__ = [
    "FakeEmbedder",
    "FakeFFmpeg",
    "FakeFrame",
    "FakeTextModel",
    "FakeTranscriber",
    "FakeVideo",
    "FakeVision",
    "FixtureFrames",
    "MemoryRecipes",
    "MemoryStore",
]
