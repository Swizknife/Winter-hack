"""Small scenes for the recipe tests: a few sentences and observations, aligned by the real
``align`` stage, then a draft that cites them by content ("@u-0001", "@v:ghee", "@f-010000") and
goes through synthesize and validate."""

from __future__ import annotations

import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from backend.app.pipeline.agents.ports import ModelRefused
from backend.app.pipeline.agents.synthesize import synthesize_job_recipe
from backend.app.pipeline.alignment.stage import align_job_evidence
from backend.app.pipeline.context import CallBudget, StageOutcome
from backend.app.pipeline.fakes import FakeEmbedder, FakeTextModel, MemoryRecipes, MemoryStore
from backend.app.pipeline.fakes.text_model import cite, evidence_in
from backend.app.pipeline.keys import (
    evidence_bundle_key,
    frames_key,
    observations_key,
    vision_windows_key,
)
from backend.app.pipeline.lexicon.loader import default_lexicon
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.speech.normalize_llm import speech_normalized_key
from backend.app.pipeline.validation.stage import validate_job_recipe

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
NOW = datetime(2026, 12, 18, 10, 6, 40, tzinfo=UTC)


def fid(t: float) -> str:
    return f"f-{round(t * 1000):06d}"


def say(
    n: int,
    start: float,
    end: float,
    text: str,
    english: str | None = "It is said.",
    *,
    corrected: str | None = None,
) -> dict[str, Any]:
    return {
        "id": f"u-{n:04d}",
        "startS": start,
        "endS": end,
        "textOriginal": text,
        "textCorrected": corrected,
        "translationEn": english,
        "languageCodes": ["hi-IN"],
        "words": [],
        "confidence": 0.9,
        "lowConfidenceSpans": [],
    }


def see(
    n: int,
    t: float,
    label: str,
    description: str | None = None,
    *,
    kind: str = "action",
    food: str | None = None,
    end: float | None = None,
) -> dict[str, Any]:
    end = t if end is None else end
    return {
        "id": f"v-{n:04d}",
        "frameIds": list(dict.fromkeys([fid(t), fid(end)])),
        "startS": t,
        "endS": end,
        "kind": kind,
        "label": label,
        "lexiconId": food,
        "description": description or f"{label.capitalize()} in the pan.",
        "confidence": 0.9,
        "uncertainty": None,
    }


def qty(
    status: str = "unknown",
    amount: float | None = None,
    unit: str | None = None,
    vague: str | None = None,
    words: str | None = None,
    cites: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "amount": amount,
        "unit": unit,
        "vagueUnit": vague,
        "descriptorOriginal": words,
        "status": status,
        "evidenceIds": list(cites),
    }


def ing(
    ref: str,
    food: str | None,
    cites: Sequence[str],
    quantity: dict[str, Any] | None = None,
    *,
    name: str | None = None,
    said: str | None = None,
) -> dict[str, Any]:
    return {
        "ref": ref,
        "name": name if name is not None else ref.capitalize(),
        "nameOriginal": said,
        "lexiconId": food,
        "quantity": quantity or qty(),
        "evidenceIds": list(cites),
    }


def do(
    text: str,
    cites: Sequence[str],
    refs: Sequence[str] = (),
    *,
    said: str | None = None,
    time: str | None = None,
    points: Sequence[tuple[str, str, Sequence[str]]] = (),
) -> dict[str, Any]:
    return {
        "instructionEn": text,
        "instructionOriginal": said,
        "evidenceIds": list(cites),
        "ingredientRefs": list(refs),
        "statedDuration": time,
        "visualCheckpoints": [
            {"description": d, "frameId": f, "evidenceIds": list(c)} for d, f, c in points
        ],
    }


def draft(
    ingredients: Sequence[dict[str, Any]], steps: Sequence[dict[str, Any]], **over: Any
) -> dict[str, Any]:
    return {
        "title": "Halwa",
        "titleOriginal": None,
        "description": None,
        "servings": None,
        "servingsEvidenceIds": [],
        "ingredients": list(ingredients),
        "steps": list(steps),
        "clarificationSeeds": [],
        **over,
    }


class ScriptedModel(FakeTextModel):
    """Answers synthesis with ``drafts`` in turn (the last one repeats) and judges claims with
    ``verdicts``.

    ``verdicts``: one mapping per verifier round, claim ref → verdict; ``None`` as a verdict leaves
    the claim out.
    """

    def __init__(
        self, drafts: Sequence[Any], verdicts: Sequence[Mapping[str, str | None]] = ()
    ) -> None:
        super().__init__()
        self.drafts, self.rounds = list(drafts), list(verdicts)
        self.asked: list[tuple[str, dict[str, Any]]] = []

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
        evidence = evidence_in(user)
        self.asked.append((schema.__name__, evidence))
        if schema.__name__ == "RecipeDraft":
            answer = self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]
            if answer == "refuse":
                raise ModelRefused
            return schema.model_validate(
                cite(answer, evidence) if isinstance(answer, dict) and "steps" in answer else answer
            )
        verdicts = (
            (self.rounds.pop(0) if len(self.rounds) > 1 else self.rounds[0]) if self.rounds else {}
        )
        if "refuse" in verdicts:
            raise ModelRefused
        return schema.model_validate(
            {
                "verdicts": [
                    {
                        "claimRef": c["claimRef"],
                        "verdict": v,
                        "citedEvidenceIds": [e["id"] for e in c["evidence"]],
                        "rationale": "Because.",
                    }
                    for c in evidence["claims"]
                    if (v := verdicts.get(c["claimRef"], "supported")) is not None
                ]
            }
        )

    def count(self, schema: str) -> int:
        return sum(name == schema for name, _ in self.asked)


@dataclass
class Result:
    recipe: dict[str, Any]
    outcome: StageOutcome
    model: ScriptedModel
    store: MemoryStore
    repository: MemoryRecipes

    def ingredient(self, food: str | None) -> dict[str, Any]:
        return next(dict(i) for i in self.recipe["ingredients"] if i["lexiconId"] == food)

    def foods(self) -> list[str | None]:
        return [i["lexiconId"] for i in self.recipe["ingredients"]]

    def codes(self) -> list[tuple[str, str, str]]:
        return [
            (i["code"], i["targetRef"], i["resolvedBy"])
            for i in self.recipe["validation"]["issues"]
        ]

    def questions(self) -> list[dict[str, Any]]:
        return list(self.recipe["clarifications"])


def scene(
    spoken: Sequence[dict[str, Any]] = (),
    seen: Sequence[dict[str, Any]] = (),
    *,
    conflicts: Mapping[str, str] | None = None,
    windows: Sequence[dict[str, Any]] | None = None,
) -> MemoryStore:
    """A store after ``align``. ``conflicts``: utterance id → a span whose number the speech model
    read differently."""
    store, lexicon = MemoryStore(), default_lexicon()
    items = []
    for u in spoken:
        foods = [
            m.entry.id
            for t in (u["textOriginal"], u["textCorrected"])
            if t
            for m in lexicon.find_in_text(t)
            if m.entry.category != "unit"
        ]
        mentions = [
            {
                "span": f,
                "kind": "ingredient",
                "lexiconId": f,
                "numeralParsed": None,
                "unitParsed": None,
                "conflict": False,
            }
            for f in foods
        ]
        if u["id"] in (conflicts or {}):
            mentions.append(
                {
                    "span": (conflicts or {})[u["id"]],
                    "kind": "quantity",
                    "lexiconId": None,
                    "numeralParsed": 5.0,
                    "unitParsed": "g",
                    "conflict": True,
                }
            )
        items.append(
            {
                "utteranceId": u["id"],
                "status": "ok",
                "corrections": [],
                "flags": [],
                "mentions": mentions,
            }
        )
    store.put_json(
        speech_normalized_key(JOB),
        {
            "jobId": JOB,
            "promptVersion": "v1",
            "lexiconVersion": 1,
            "asrCorrection": True,
            "items": items,
            "transcript": {
                "jobId": JOB,
                "source": "fixture",
                "utterances": [dict(u) for u in spoken],
            },
        },
    )
    times = sorted({int(f[2:]) / 1000 for o in seen for f in o["frameIds"]})
    store.put_json(
        frames_key(JOB),
        [
            {
                "id": fid(t),
                "tS": t,
                "s3Key": f"jobs/{JOB}/frames/{fid(t)}.jpg",
                "width": 768,
                "height": 432,
                "sampling": "coarse",
                "sharpness": 100.0,
            }
            for t in times
        ],
    )
    store.put_json(observations_key(JOB), [dict(o) for o in seen])
    align_job_evidence(
        JOB,
        store=store,
        embedder=FakeEmbedder(),
        embedding_model_id="fake",
        workdir=Path(tempfile.mkdtemp()),
    )
    if windows is not None:
        store.put_json(vision_windows_key(JOB), {"windows": list(windows)})
    return store


def window(
    n: int,
    start: float,
    end: float,
    status: str = "analyzed",
    *,
    says: Sequence[str] = (),
    ambiguity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "windowId": f"w-{n:02d}",
        "startS": start,
        "endS": end,
        "status": status,
        "utteranceIds": list(says),
        "ambiguity": ambiguity,
    }


def cook(
    store: MemoryStore,
    *drafts: Any,
    verdicts: Sequence[Mapping[str, str | None]] = (),
    budget: CallBudget | None = None,
    repository: MemoryRecipes | None = None,
    **kwargs: Any,
) -> Result:
    """synthesize, then validate. The second draft, if any, is what the repair call answers."""
    model, budget = ScriptedModel(drafts, verdicts), budget or CallBudget()
    repository = repository or MemoryRecipes()
    synthesize_job_recipe(JOB, store=store, text_model=model, budget=budget)
    kwargs.setdefault("now", lambda: NOW)
    outcome = validate_job_recipe(
        JOB, store=store, repository=repository, text_model=model, budget=budget, **kwargs
    )
    recipe = repository.get_recipe(JOB)
    assert recipe is not None
    return Result(wire(recipe), outcome, model, store, repository)


def evidence_of(store: MemoryStore) -> dict[str, dict[str, Any]]:
    return {e["id"]: e for e in store.get_json(evidence_bundle_key(JOB))["evidence"]}
