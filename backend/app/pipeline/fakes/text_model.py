"""FakeTextModel: replays recorded structured outputs. No model call, no network."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

RESPONSES_DIR = Path(__file__).resolve().parent / "responses"
RECORDED = {
    "SpeechNormalizationOutput": "speech_normalize.json",
    "RecipeDraft": "recipe_draft.json",
}

Responder = Callable[[str, str, str, type[BaseModel]], Mapping[str, Any]]


class FakeTextModel:
    """Implements the TextModel port.

    Without arguments it answers each schema with its recorded file (``RECORDED``), which is built
    from the gajar ka halwa fixtures. Evidence IDs depend on the run, so the recorded draft cites by
    content ("@u-0004", "@f-018500", "@v:ghee") and the fake looks up the IDs in the prompt it is
    given, dropping what is not there. For ``ClaimVerdicts`` it calls every claim supported.
    ``responses`` maps a schema name to an answer; ``responder``
    computes one per call.
    ``calls`` records every request, for tests.
    """

    def __init__(
        self,
        responses: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        responder: Responder | None = None,
    ) -> None:
        self._responses = dict(responses or {})
        self._responder = responder
        self.calls: list[dict[str, str]] = []

    def structured(
        self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str
    ) -> BaseModel:
        self.calls.append(
            {
                "role": role,
                "system": system,
                "user": user,
                "schema": schema.__name__,
                "effort": effort,
            }
        )
        if self._responder is not None:
            data = self._responder(role, system, user, schema)
        elif schema.__name__ in self._responses:
            data = self._responses[schema.__name__]
        elif schema.__name__ in RECORDED:
            data = json.loads(
                (RESPONSES_DIR / RECORDED[schema.__name__]).read_text(encoding="utf-8")
            )
            data = cite(data, evidence_in(user)) if schema.__name__ == "RecipeDraft" else data
        elif schema.__name__ == "ClaimVerdicts":
            data = {
                "verdicts": [
                    {
                        "claimRef": c["claimRef"],
                        "verdict": "supported",
                        "rationale": "Recorded.",
                        "citedEvidenceIds": [e["id"] for e in c["evidence"]],
                    }
                    for c in evidence_in(user)["claims"]
                ]
            }
        else:
            raise KeyError(f"no recorded answer for {schema.__name__}")
        return schema.model_validate(data)


def evidence_in(user: str) -> dict[str, Any]:
    """The JSON inside the prompt's ``<evidence>`` block."""
    data: dict[str, Any] = json.loads(user.split("<evidence>\n", 1)[1].split("\n</evidence>", 1)[0])
    return data


def cite(data: Any, evidence: Mapping[str, Any]) -> Any:
    """Replace every "@…" entry of a list with the evidence IDs it stands for (none, when the run
    has no such item)."""
    ids: dict[str, list[str]] = {}
    for e in evidence["evidence"]:
        ref = e.get("utteranceId") or e.get("frameId") or f"v:{e.get('label')}"
        ids.setdefault(f"@{ref}", []).append(e["id"])

    def walk(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [
                y
                for item in x
                for y in (
                    ids.get(item, [])
                    if isinstance(item, str) and item.startswith("@")
                    else [walk(item)]
                )
            ]
        return x

    return walk(data)
