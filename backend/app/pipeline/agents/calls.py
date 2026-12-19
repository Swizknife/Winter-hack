"""One text-model call under the job's budget, with the one schema retry the md allows (M3 prompt
§14).

An answer that does not fit the schema is asked for once more, with the errors. If that one does not
fit either, the stage fails with a retryable ``processing_failed``. Throttling and other errors pass
through for the runner.
"""

from __future__ import annotations

import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from backend.app.pipeline.agents.ports import TextModel
from backend.app.pipeline.context import CallBudget, StageError

M = TypeVar("M", bound=BaseModel)
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,40}")


def _errors(exc: ValidationError) -> str:
    """Where and why, in our own words. No values: they are model output, and would be echoed as
    instructions."""
    lines = []
    for e in exc.errors(include_url=False, include_input=False, include_context=False)[:20]:
        where = ".".join(
            str(p) if isinstance(p, int) or _FIELD.fullmatch(str(p)) else "?" for p in e["loc"]
        )
        lines.append(f"- {where or 'answer'}: {e['type']}")
    return "\n".join(lines)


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
) -> M | None:
    """The model's answer, or None when the budget allows no call. ``failed`` is the user-safe
    failure text."""
    problem = ""
    for attempt in range(2):
        if not budget.take("llm"):
            if attempt == 0:
                return None
            break
        prompt = (
            user
            if attempt == 0
            else (
                f"{user}\n\nYour previous answer did not match the required format. "
                f"Answer again in full and fix these fields:\n{problem}"
            )
        )
        try:
            answer = text_model.structured(
                role=role, system=system, user=prompt, schema=schema, effort=effort
            )
        except ValidationError as exc:
            problem = _errors(exc)
            continue
        if isinstance(answer, schema):
            return answer
        problem = f"- answer: not a {schema.__name__}"
    raise StageError(
        "processing_failed",
        True,
        failed,
        log_detail=f"{role}: no valid {schema.__name__} after a retry",
    )
