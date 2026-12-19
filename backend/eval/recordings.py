"""What a live evaluation paid for besides the pipeline itself: the judges' answers and the
evaluation's own embeddings. A replay reads them back, so it is free and always gives the same
report."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.context import CallBudget, StageError
from backend.eval.judges.judge import Judge
from backend.eval.metrics.common import Embed
from backend.eval.runners import NotRecorded

JUDGE_CALLS_PER_VIDEO = 12  # the two rubrics with a retry each, and borderline ingredient pairs


@dataclass(frozen=True)
class EvalModels:
    """Which models graded. ``judges``: name → model ID."""

    embedding: str
    judges: dict[str, str] = field(default_factory=dict)

    def save(self, cache: Path) -> None:
        cache.mkdir(parents=True, exist_ok=True)
        text = json.dumps(asdict(self), indent=1)
        (cache / "models.json").write_text(text, encoding="utf-8")

    @classmethod
    def load(cls, cache: Path) -> EvalModels:
        path = cache / "models.json"
        if not path.is_file():
            raise NotRecorded(
                "There are no recordings of real videos on this computer. Run with --mode live "
                "once, or use --split fixture to check the harness on the synthetic sample."
            )
        return cls(**json.loads(path.read_text(encoding="utf-8")))


class FolderStore:
    """The ``AnswerStore`` of ``SavedAnswers``, in one folder on disk."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, key: str) -> Path:
        return self._folder / key.rpartition("/")[2]

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def get_json(self, key: str) -> Any:
        return json.loads(self._path(key).read_text(encoding="utf-8"))

    def put_json(self, key: str, obj: Any) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        self._path(key).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class NoCalls:
    """The text model of a replay. A question without a recorded answer stays unanswered, as it did
    in the live run, and is counted (``judge_unanswered``)."""

    def structured(
        self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str
    ) -> BaseModel:
        raise StageError("processing_failed", False, "Not recorded.")


def recorded_judge(name: str, model_id: str, text_model: Any, cache: Path) -> Judge:
    """A judge that keeps its answers below the folder of the video they are about."""

    def saved(video: str) -> SavedAnswers:
        return SavedAnswers(FolderStore(cache / video / name), video, {"judge": model_id})

    return Judge(name, text_model, CallBudget(max_llm_calls=JUDGE_CALLS_PER_VIDEO), saved=saved)


class RecordedEmbeddings:
    """``Embed`` with a file per text, named by its hash. ``embed`` is None in a replay."""

    def __init__(self, cache: Path, model_id: str, embed: Embed | None) -> None:
        self._folder = cache / "embeddings" / _hash(model_id)[:12]
        self._embed = embed

    def __call__(self, texts: list[str]) -> list[list[float]]:
        missing = [t for t in dict.fromkeys(texts) if not self._path(t).is_file()]
        if missing and self._embed is None:
            raise NotRecorded("The embeddings of these videos were not recorded. Run it live once.")
        if missing and self._embed is not None:
            self._folder.mkdir(parents=True, exist_ok=True)
            for text, vector in zip(missing, self._embed(missing), strict=True):
                self._path(text).write_text(json.dumps(vector), encoding="utf-8")
        return [json.loads(self._path(t).read_text(encoding="utf-8")) for t in texts]

    def _path(self, text: str) -> Path:
        return self._folder / f"{_hash(text)}.json"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def replay(cache: Path) -> tuple[RecordedEmbeddings, list[Judge], EvalModels]:
    """The graders of the last live run, answering from their recordings."""
    models = EvalModels.load(cache)
    judges = [
        recorded_judge(n, model_id, NoCalls(), cache) for n, model_id in models.judges.items()
    ]
    return RecordedEmbeddings(cache, models.embedding, None), judges, models
