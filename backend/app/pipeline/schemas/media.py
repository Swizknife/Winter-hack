"""frames_coarse's internal artifact. ``frames.json`` holds the contract's ``Frame``
(INTEGRATION_CONTRACT §5.2).

``frames_coarse.json`` is M3-internal: the kept candidates with their perceptual hash, so
frames_dense can drop near-duplicates without downloading the JPEGs again. Later stages read only
``frames.json``.
"""

from __future__ import annotations

from typing import Literal

from backend.app.pipeline.schemas.base import SchemaModel

Sampling = Literal["coarse", "scene", "motion", "dense"]


class CoarseFrame(SchemaModel):
    """A ``Frame`` with its hash. ``t_s`` keeps the full decoded precision: the contract's ``Frame``
    rounds to the millisecond, which is not enough to find the same frame again in a 120 fps or
    variable-rate clip."""

    id: str
    t_s: float
    s3_key: str
    width: int
    height: int
    sampling: Sampling
    sharpness: float | None
    phash: str  # 16 hex digits


class CoarseFrames(SchemaModel):
    job_id: str
    duration_s: float
    frames: list[CoarseFrame]
