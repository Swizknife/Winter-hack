"""FakeTranscriber: replays a recorded Transcribe result. No AWS call, no network."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from backend.app.pipeline.speech.transcribe import PollStatus, job_name

DEFAULT_FIXTURE = (
    Path(__file__).resolve().parents[4]
    / "contracts"
    / "fixtures"
    / "gajar_ka_halwa"
    / "transcribe_raw.json"
)


class FakeTranscriber:
    """Implements the Transcriber port.

    ``polls_until_done`` IN_PROGRESS answers come before the final one; ``fail_reason`` makes the
    job end FAILED.
    ``calls`` records every port call, for tests.
    """

    def __init__(
        self,
        raw: dict[str, Any] | None = None,
        *,
        fixture: Path = DEFAULT_FIXTURE,
        attempt: int = 1,
        polls_until_done: int = 0,
        fail_reason: str | None = None,
    ) -> None:
        self._raw = raw if raw is not None else json.loads(fixture.read_text(encoding="utf-8"))
        self._attempt = attempt
        self._pending = polls_until_done
        self._fail_reason = fail_reason
        self._started: set[str] = set()
        self.calls: list[tuple[str, str]] = []

    def start(self, job_id: str, media_key: str, language_hint: str) -> str:
        if language_hint not in ("hi-en", "hi"):
            raise ValueError(f"language_hint must be 'hi-en' or 'hi', not {language_hint!r}")
        name = job_name(job_id, self._attempt)
        self.calls.append(("start", name))
        self._started.add(name)
        return name

    def poll(self, transcription_job_name: str) -> PollStatus:
        self.calls.append(("poll", transcription_job_name))
        if transcription_job_name not in self._started:
            raise KeyError(transcription_job_name)
        if self._pending > 0:
            self._pending -= 1
            return "IN_PROGRESS"
        return "FAILED" if self._fail_reason is not None else "COMPLETED"

    def failure_reason(self, transcription_job_name: str) -> str | None:
        return self._fail_reason

    def fetch(self, transcription_job_name: str) -> dict[str, Any]:
        self.calls.append(("fetch", transcription_job_name))
        if transcription_job_name not in self._started:
            raise KeyError(transcription_job_name)
        return copy.deepcopy(self._raw)
