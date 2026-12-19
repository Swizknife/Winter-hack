"""Model answers that were already paid for, so that a retry never asks for them again (M3 prompt
§14, docs/COST_MODEL.md §3 "checkpoint caching").

A stage writes its artifact only when it is finished. When it fails half way, on a timeout after 19
of 20 windows for example, the worker runs it again from the start. Each usable answer is therefore
stored the moment it arrives, as an object of its own (``artifacts/model_answers/<hash>.json``), and
the second run finds it there. A stored answer takes nothing from the call budget.

The hash covers everything that could change the answer: the role and its model, the prompt, the
schema, the effort, the pictures, and which of several identical runs it was. A refusal is an answer
too. An answer that did not fit its schema is not stored, since asking again is the point of a
retry. A stored file that cannot be read counts as missing, and a failure to store one costs at most
a repeated call, so neither ever fails the job.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from backend.app.pipeline.keys import model_answer_key
from backend.app.pipeline.schemas.base import wire


class AnswerStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) used here."""

    def exists(self, key: str) -> bool: ...
    def get_json(self, key: str) -> Any: ...
    def put_json(self, key: str, obj: Any) -> None: ...


@dataclass(frozen=True)
class Saved[M: BaseModel]:
    """A stored answer. ``answer`` is None when the model refused."""

    answer: M | None


class SavedAnswers:
    """The stored answers of one job. Thread-safe: vision windows run concurrently."""

    def __init__(
        self, store: AnswerStore, job_id: str, models: Mapping[str, str] | None = None
    ) -> None:
        """``models``: role → what answers it (a model ID, plus anything else that matters). After a
        change of model the old answers are not used."""
        self._store = store
        self._job_id = job_id
        self._models = dict(models or {})
        self._lock = threading.Lock()
        self._reused = 0
        self._not_saved = 0

    def question(self, role: str, **parts: Any) -> str:
        """The storage key of one question. ``parts`` must be plain JSON values."""
        asked = {"role": role, "model": self._models.get(role, ""), **parts}
        text = json.dumps(asked, ensure_ascii=False, sort_keys=True)
        return model_answer_key(self._job_id, hashlib.sha256(text.encode()).hexdigest())

    def get[M: BaseModel](self, question: str, schema: type[M]) -> Saved[M] | None:
        try:
            if not self._store.exists(question):
                return None
            stored = self._store.get_json(question)
            refused = stored["refused"] is True
            found = Saved(None if refused else schema.model_validate(stored["answer"]))
        except (KeyError, TypeError, ValueError, ValidationError):
            return None
        with self._lock:
            self._reused += 1
        return found

    def put(self, question: str, answer: BaseModel | None) -> None:
        """Store an answer, or a refusal (None)."""
        record = {"refused": answer is None, "answer": None if answer is None else wire(answer)}
        try:
            self._store.put_json(question, record)
        except Exception:  # the answer itself is in hand; only a retry would have to ask again
            with self._lock:
                self._not_saved += 1

    @property
    def reused(self) -> int:
        with self._lock:
            return self._reused

    def metrics(self) -> dict[str, float]:
        """Counts for the stage's metrics; nothing when there is nothing to say."""
        with self._lock:
            counts = {"calls_reused": self._reused, "answers_not_saved": self._not_saved}
        return {name: float(n) for name, n in counts.items() if n}
