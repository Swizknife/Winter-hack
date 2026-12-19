"""FixtureFrames: the frames of the recorded gajar ka halwa run, whatever video was uploaded.

The recorded vision answers cite frames by ID, and an ID is a time in the recorded video. Frames cut
from another video (or sampled a little differently) would not match them, so fixture mode replays
the frames as well. The pictures are the ones marked "FIXTURE" (INTEGRATION_CONTRACT §10).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.contracts.models import Frame
from backend.app.pipeline.context import StageOutcome
from backend.app.pipeline.keys import frame_key, frames_coarse_key, frames_key
from backend.app.pipeline.media.normalize import MediaStore
from backend.app.pipeline.media.quality import load_gray, phash, phash_hex
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.schemas.media import CoarseFrame, CoarseFrames

FIXTURE = Path(__file__).resolve().parents[4] / "contracts" / "fixtures" / "gajar_ka_halwa"


class FixtureFrames:
    """Stands in for ``extract_coarse_frames`` and ``extract_dense_frames``: the same artifacts
    under the same keys, and an existing artifact is reused in the same way."""

    def __init__(self, directory: Path = FIXTURE) -> None:
        self._pictures = directory / "frames"
        self._frames: list[dict[str, Any]] = json.loads(
            (directory / "frames.json").read_text(encoding="utf-8")
        )
        job = json.loads((directory / "job_queued.json").read_text(encoding="utf-8"))
        self._duration_s = float(job["media"]["durationS"])

    def _upload(self, job_id: str, store: MediaStore, ids: list[str]) -> list[str]:
        keys = []
        for frame_id in ids:
            key = frame_key(job_id, frame_id)
            store.put_file(key, self._pictures / f"{frame_id}.jpg", "image/jpeg")
            keys.append(key)
        return keys

    def coarse(self, job_id: str, store: MediaStore) -> StageOutcome:
        key = frames_coarse_key(job_id)
        chosen = [f for f in self._frames if f["sampling"] != "dense"]
        metrics = {"frames": float(len(chosen))}
        detail = f"{len(chosen)} frames picked from the video."
        if store.exists(key):
            return StageOutcome([key], detail, {"reused": 1.0, **metrics})
        record = CoarseFrames(
            job_id=job_id,
            duration_s=self._duration_s,
            frames=[
                CoarseFrame.model_validate(
                    {
                        **f,
                        "s3Key": frame_key(job_id, f["id"]),
                        "phash": phash_hex(phash(load_gray(self._pictures / f"{f['id']}.jpg")[0])),
                    }
                )
                for f in chosen
            ],
        )
        keys = self._upload(job_id, store, [f["id"] for f in chosen])
        store.put_json(key, record.wire())
        return StageOutcome([*keys, key], detail, metrics)

    def dense(self, job_id: str, store: MediaStore) -> StageOutcome:
        key = frames_key(job_id)
        metrics = {"frames": float(len(self._frames))}
        detail = f"{len(self._frames)} frames ready for analysis."
        if store.exists(key):
            return StageOutcome([key], detail, {"reused": 1.0, **metrics})
        keys = self._upload(job_id, store, [f["id"] for f in self._frames])
        frames = [
            Frame.model_validate({**f, "s3Key": frame_key(job_id, f["id"])}) for f in self._frames
        ]
        store.put_json(key, [wire(f) for f in frames])
        return StageOutcome([*keys, key], detail, metrics)
