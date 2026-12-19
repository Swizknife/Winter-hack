"""One text-model call under the job's budget, with the one schema retry the md allows (M3 prompt
§14). The vision stage builds its retry from the same two helpers.

An answer that does not fit the schema is asked for once more, with the errors. If that one does not
fit either, the stage fails with a retryable ``processing_failed``. Throttling and other errors pass
through for the runner. An answer that is already stored (pipeline/answers.py) is returned without a
call and without taking anything from the budget.
"""

from __future__ import annotations

import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from backend.app.pipeline.agents.ports import AnswerCutOff, ModelRefused, TextModel
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.context import CallBudget, StageError

M = TypeVar("M", bound=BaseModel)
CUT_OFF = "- answer: cut off at the length limit. Keep every text short."
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,40}")


def schema_errors(exc: ValidationError) -> str:
    """Where and why, in our own words. No values: they are model output, and would be echoed as
    instructions."""
    lines = []
    for e in exc.errors(include_url=False, include_input=False, include_context=False)[:20]:
        where = ".".join(
            str(p) if isinstance(p, int) or _FIELD.fullmatch(str(p)) else "?" for p in e["loc"]
        )
        lines.append(f"- {where or 'answer'}: {e['type']}")
    return "\n".join(lines)


def retry_prompt(user: str, problem: str) -> str:
    """The same question, followed by what was wrong with the last answer."""
    return (
        f"{user}\n\nYour previous answer did not match the required format. "
        f"Answer again in full and fix these fields:\n{problem}"
    )


def ask[M: BaseModel](
    text_model: TextModel,
    budget: CallBudget,
    *,
    role: str,
    system: str,
    user: str,
    schema: type[M],
    effort: str,
    failed: str,
    answers: SavedAnswers | None = None,
) -> M | None:
    """The model's answer, or None when the budget allows no call. ``failed`` is the user-safe
    failure text. An answer to the retry is stored under the question it finally answers."""
    question = ""
    if answers is not None:
        question = answers.question(
            role, system=system, user=user, schema=schema.__name__, effort=effort
        )
        saved = answers.get(question, schema)
        if saved is not None:
            if saved.answer is None:
                raise ModelRefused
            return saved.answer
    problem = ""
    for attempt in range(2):
        if not budget.take("llm"):
            if attempt == 0:
                return None
            break
        prompt = user if attempt == 0 else retry_prompt(user, problem)
        try:
            answer = text_model.structured(
                role=role, system=system, user=prompt, schema=schema, effort=effort
            )
        except ValidationError as exc:
            problem = schema_errors(exc)
            continue
        except AnswerCutOff:
            problem = CUT_OFF
            continue
        except ModelRefused:
            if answers is not None:
                answers.put(question, None)
            raise
        if isinstance(answer, schema):
            if answers is not None:
                answers.put(question, answer)
            return answer
        problem = f"- answer: not a {schema.__name__}"
    raise StageError(
        "processing_failed",
        True,
        failed,
        log_detail=f"{role}: no valid {schema.__name__} after a retry",
    )
