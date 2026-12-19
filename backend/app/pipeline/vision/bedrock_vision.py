"""The ``VisionModel`` port on Amazon Bedrock (docs/AI_PIPELINE.md §2.6): the prompt's text, then
each frame after its caption, in time order."""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from backend.app.pipeline.agents.clients import Image, Question, answer
from backend.app.pipeline.agents.models import Clients, max_tokens
from backend.app.pipeline.agents.ports import ModelRefused
from backend.app.pipeline.schemas.vision import VisionWindowInput, VisionWindowOutput
from backend.app.pipeline.usage import UsageMeter
from backend.app.pipeline.vision.ports import VisionRefused
from backend.app.pipeline.vision.windows import frame_caption

ReadImage = Callable[[str], bytes]


class FileStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) used here."""

    def download(self, key: str, path: Path) -> None: ...


class JobImages:
    """The frames of one job by S3 key, each downloaded once: a window is looked at in up to four
    calls, and the best frames are embedded as well. A job has at most MAX_FRAMES_TOTAL small
    JPEGs, about 15 MB."""

    def __init__(self, store: FileStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._images: dict[str, bytes] = {}

    def __call__(self, key: str) -> bytes:
        with self._lock:
            known = self._images.get(key)
        if known is not None:
            return known
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.jpg"
            self._store.download(key, path)
            image = path.read_bytes()
        with self._lock:
            self._images[key] = image
        return image


class BedrockVision:
    """``role`` is ``vision``, or ``vision_escalation`` for a second look by the escalation
    model."""

    def __init__(
        self,
        clients: Clients,
        models: Mapping[str, str],
        images: ReadImage,
        meter: UsageMeter,
        *,
        effort: str,
        limit: int,
        role: str = "vision",
    ) -> None:
        self._client, self._model_id = clients.for_role(role), models[role]
        self._images, self._meter, self._role = images, meter, role
        self._effort, self._max_tokens = effort, max_tokens(role, limit)

    def analyze_window(self, window: VisionWindowInput) -> VisionWindowOutput:
        parts: list[str | Image] = [window.user]
        for frame in window.frames:
            parts += [frame_caption(frame.frame_id, frame.t_s), Image(self._images(frame.s3_key))]
        question = Question(
            model_id=self._model_id,
            system=window.system,
            parts=parts,
            schema=VisionWindowOutput,
            effort=self._effort,
            max_tokens=self._max_tokens,
        )
        try:
            return answer(
                self._client, question, VisionWindowOutput, role=self._role, meter=self._meter
            )
        except ModelRefused:
            raise VisionRefused from None
