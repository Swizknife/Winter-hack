"""pipeline/answers.py: a retry never repeats a completed model call (M3 prompt §14). The vision,
align and validate stages have their own tests of this next to their other tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.app.pipeline.agents.calls import ask
from backend.app.pipeline.agents.ports import AnswerCutOff, ModelRefused
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.context import CallBudget, StageError
from backend.app.pipeline.fakes import FakeTextModel, MemoryStore
from backend.app.pipeline.keys import transcript_key
from backend.app.pipeline.schemas.speech import SpeechNormalizationOutput
from backend.app.pipeline.speech.normalize_llm import normalize_job_speech, speech_normalized_key

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
ANSWER = SpeechNormalizationOutput(items=[])


class Scripted:
    """A text model that gives its ``steps`` in turn: an answer, or an error to raise."""

    def __init__(self, *steps: Any) -> None:
        self.steps = list(steps)
        self.users: list[str] = []

    def structured(
        self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str
    ) -> Any:
        self.users.append(user)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def put(model: Any, answers: SavedAnswers | None, budget: CallBudget, **changes: Any) -> Any:
    question = {"role": "speech", "system": "s", "user": "u", "effort": "medium", **changes}
    return ask(
        model,
        budget,
        schema=SpeechNormalizationOutput,
        failed="It failed.",
        answers=answers,
        **question,
    )


def test_the_same_question_is_answered_from_the_store_without_a_call() -> None:
    store, budget, model = MemoryStore(), CallBudget(), Scripted(ANSWER)
    assert put(model, SavedAnswers(store, JOB), budget) == ANSWER
    later = SavedAnswers(store, JOB)
    assert put(model, later, budget) == ANSWER
    assert len(model.users) == 1 and budget.used("llm") == 1
    assert later.metrics() == {"calls_reused": 1.0}
    assert all(k.startswith(f"jobs/{JOB}/artifacts/model_answers/") for k in store.objects)


def test_a_stored_answer_is_there_even_when_the_budget_is_spent() -> None:
    store, budget = MemoryStore(), CallBudget(max_llm_calls=1)
    put(Scripted(ANSWER), SavedAnswers(store, JOB), budget)
    assert budget.remaining("llm") == 0
    assert put(Scripted(), SavedAnswers(store, JOB), budget) == ANSWER
    assert put(Scripted(), SavedAnswers(store, JOB), budget, user="another question") is None


@pytest.mark.parametrize(
    "change",
    [{"role": "agent"}, {"system": "x"}, {"user": "x"}, {"effort": "high"}],
    ids=lambda c: next(iter(c)),
)
def test_a_different_question_is_asked(change: dict[str, str]) -> None:
    store, model = MemoryStore(), Scripted(ANSWER, ANSWER)
    put(model, SavedAnswers(store, JOB), CallBudget())
    put(model, SavedAnswers(store, JOB), CallBudget(), **change)
    assert len(model.users) == 2


def test_after_a_change_of_model_the_old_answers_are_not_used() -> None:
    store, model = MemoryStore(), Scripted(ANSWER, ANSWER)
    for model_id in ("one", "two"):
        put(model, SavedAnswers(store, JOB, {"speech": model_id}), CallBudget())
    assert len(model.users) == 2


def test_a_refusal_is_remembered() -> None:
    store, model = MemoryStore(), Scripted(ModelRefused())
    for _ in range(2):
        with pytest.raises(ModelRefused):
            put(model, SavedAnswers(store, JOB), CallBudget())
    assert len(model.users) == 1


def test_an_answer_to_the_second_try_is_stored_under_the_first_question() -> None:
    store, budget = MemoryStore(), CallBudget()
    model = Scripted(AnswerCutOff(), ANSWER)
    put(model, SavedAnswers(store, JOB), budget)
    assert "cut off at the length limit" in model.users[1] and budget.used("llm") == 2
    assert put(model, SavedAnswers(store, JOB), budget) == ANSWER and len(model.users) == 2


def test_an_answer_without_a_usable_shape_is_not_stored() -> None:
    store = MemoryStore()
    with pytest.raises(StageError) as failed:
        put(Scripted(AnswerCutOff(), {"not": "it"}), SavedAnswers(store, JOB), CallBudget())
    assert failed.value.retryable and store.objects == {}


@pytest.mark.parametrize(
    "broken", [b"not json", b"[]", b"{}", b'{"refused": false, "answer": {"items": 5}}']
)
def test_a_stored_file_that_cannot_be_read_counts_as_missing(broken: bytes) -> None:
    store, model = MemoryStore(), Scripted(ANSWER, ANSWER)
    put(model, SavedAnswers(store, JOB), CallBudget())
    for key in store.objects:
        store.objects[key] = broken
    assert put(model, SavedAnswers(store, JOB), CallBudget()) == ANSWER
    assert len(model.users) == 2


def test_an_answer_that_cannot_be_stored_is_still_used() -> None:
    class ReadOnly(MemoryStore):
        def put_json(self, key: str, obj: Any) -> None:
            raise TimeoutError("storage is down")

    answers = SavedAnswers(ReadOnly(), JOB)
    assert put(Scripted(ANSWER), answers, CallBudget()) == ANSWER
    assert answers.metrics() == {"answers_not_saved": 1.0}


# --- speech_normalize -----------------------------------------------------------------------------


class FailsOn(FakeTextModel):
    """The recorded answers, with a timeout on one call."""

    def __init__(self, call: int) -> None:
        super().__init__()
        self.left = call

    def structured(self, **question: Any) -> BaseModel:
        self.left -= 1
        answer = super().structured(**question)
        if self.left == 0:
            raise TimeoutError("read timed out")
        return answer


def test_speech_normalize_asks_only_for_the_parts_that_are_missing() -> None:
    def new_store() -> MemoryStore:
        store = MemoryStore()
        store.put_json(
            transcript_key(JOB),
            json.loads((FIXTURES / "transcript.json").read_text(encoding="utf-8")),
        )
        return store

    def run(store: MemoryStore, model: FakeTextModel, budget: CallBudget) -> Any:
        return normalize_job_speech(
            JOB, store=store, text_model=model, budget=budget, max_per_call=5
        )

    smooth = new_store()
    calls = int(run(smooth, FakeTextModel(), CallBudget()).metrics["calls"])
    assert calls > 1
    store, budget, model = new_store(), CallBudget(), FailsOn(calls)
    with pytest.raises(TimeoutError):  # the worker's retry policy needs to see this
        run(store, model, budget)
    outcome = run(store, model, budget)
    assert len(model.calls) == calls + 1 == budget.used("llm")
    assert outcome.metrics["calls_reused"] == calls - 1 and outcome.metrics["calls"] == 1.0
    key = speech_normalized_key(JOB)
    assert store.get_json(key) == smooth.get_json(key)
