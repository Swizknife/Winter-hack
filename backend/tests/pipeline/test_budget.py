"""context.CallBudget: per-job model-call caps (docs/MODEL_STRATEGY.md §5)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.pipeline.context import CallBudget


def test_defaults_match_the_md() -> None:
    budget = CallBudget()
    assert budget.limits == {"llm": 8, "vision": 40} and budget.max_output_tokens == 16000


def test_take_until_the_limit() -> None:
    budget = CallBudget(max_llm_calls=2, max_vision_calls=1)
    assert [budget.take("llm") for _ in range(3)] == [True, True, False]
    assert budget.used("llm") == 2 and budget.remaining("llm") == 0
    assert budget.take("vision") and not budget.take("vision")


def test_concurrent_takes_never_exceed_the_limit() -> None:
    budget = CallBudget(max_vision_calls=40)
    with ThreadPoolExecutor(max_workers=16) as pool:
        taken = list(pool.map(lambda _: budget.take("vision"), range(500)))
    assert sum(taken) == 40 and budget.used("vision") == 40


def test_calls_that_were_not_made_can_be_given_back() -> None:
    budget = CallBudget(max_vision_calls=3)
    for _ in range(3):
        budget.take("vision")
    budget.give_back("vision", 2)
    assert budget.used("vision") == 1 and budget.take("vision")
    with pytest.raises(ValueError):
        budget.give_back("vision", 3)


def test_negative_limits_are_rejected() -> None:
    with pytest.raises(ValueError):
        CallBudget(max_llm_calls=-1)
