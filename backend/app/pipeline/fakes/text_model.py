"""FakeTextModel: replays recorded structured outputs. No model call, no network."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

RESPONSES_DIR = Path(__file__).resolve().parent / "responses"
RECORDED = {"SpeechNormalizationOutput": "speech_normalize.json"}

Responder = Callable[[str, str, str, type[BaseModel]], Mapping[str, Any]]


class FakeTextModel:
    """Implements the TextModel port.

    Without arguments it answers each schema with its recorded file (``RECORDED``), which is built from the
    gajar ka halwa fixtures. ``responses`` maps a schema name to an answer; ``responder`` computes one per call.
    ``calls`` records every request, for tests.
    """

    def __init__(self, responses: Mapping[str, Mapping[str, Any]] | None = None, *,
                 responder: Responder | None = None) -> None:
        self._responses = dict(responses or {})
        self._responder = responder
        self.calls: list[dict[str, str]] = []

    def structured(self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str) -> BaseModel:
        self.calls.append({"role": role, "system": system, "user": user, "schema": schema.__name__,
                           "effort": effort})
        if self._responder is not None:
            data = self._responder(role, system, user, schema)
        elif schema.__name__ in self._responses:
            data = self._responses[schema.__name__]
        elif schema.__name__ in RECORDED:
            data = json.loads((RESPONSES_DIR / RECORDED[schema.__name__]).read_text(encoding="utf-8"))
        else:
            raise KeyError(f"no recorded answer for {schema.__name__}")
        return schema.model_validate(data)
