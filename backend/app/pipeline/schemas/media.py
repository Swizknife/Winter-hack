"""Frame records (INTEGRATION_CONTRACT §6 ``Frame``) and frames_coarse's internal artifact.

``FrameRecord`` mirrors the contract's ``Frame`` field for field until M2's contracts package exists.
``frames_coarse.json`` is M3-internal: the kept candidates with their perceptual hash, so frames_dense can drop
near-duplicates without downloading the JPEGs again. Later stages read only ``frames.json``.
"""

from __future__ import annotations

from typing import Literal

from app.pipeline.schemas.base import SchemaModel

Sampling = Literal["coarse", "scene", "motion", "dense"]


class FrameRecord(SchemaModel):
    id: str                      # f-018500
    t_s: float                   # decoded presentation timestamp in normalized.mp4
    s3_key: str                  # never a URL
    width: int
    height: int
    sampling: Sampling
    sharpness: float | None


class CoarseFrame(FrameRecord):
    phash: str                   # 16 hex digits


class CoarseFrames(SchemaModel):
    job_id: str
    duration_s: float
    frames: list[CoarseFrame]
