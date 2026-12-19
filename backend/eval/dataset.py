"""Labels, splits and configs. Only videos listed in ``splits.yaml`` with a consent record are
evaluated."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from backend.app.pipeline.config import PROMPT_VERSION

ROOT = Path(__file__).resolve().parent
FIXTURE_VIDEO = "v000_fixture_gajar"
SPLITS = ("dev", "test", "fixture")


class EvalError(Exception):
    """The run cannot start. The message says what to do about it."""


@dataclass(frozen=True)
class Config:
    name: str
    pipeline: dict[str, Any]
    thresholds: dict[str, float]

    @property
    def digest(self) -> str:
        """Of what decides the pipeline's output. The config's name and the metric thresholds do
        not."""
        text = json.dumps([self.pipeline, PROMPT_VERSION], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]


def _yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_config(name: str, root: Path = ROOT) -> Config:
    path = root / "configs" / f"{name}.yaml"
    if not name.replace("_", "").isalnum() or not path.is_file():
        known = ", ".join(sorted(p.stem for p in (root / "configs").glob("*.yaml")))
        raise EvalError(f"No config named {name!r}. There are: {known}")
    base, own = _yaml(root / "configs" / "baseline.yaml"), _yaml(path)
    unknown = set(own) - set(base)
    unknown |= {k for part in base for k in set(own.get(part, {})) - set(base[part])}
    if unknown:
        raise EvalError(f"Config {name} sets unknown options: {', '.join(sorted(unknown))}")
    merged = {part: {**base[part], **own.get(part, {})} for part in base}
    return Config(name, merged["pipeline"], merged["thresholds"])


def load_labels(split: str, root: Path = ROOT) -> list[dict[str, Any]]:
    if split == "fixture":
        return [_yaml(root / "fixtures" / f"{FIXTURE_VIDEO}.yaml")]
    ids = _yaml(root / "splits.yaml")[split]
    if not ids:
        raise EvalError(
            f"The {split} split has no videos yet. Add labelled, consented videos to "
            "backend/eval/splits.yaml, "
            "or use --split fixture to check the harness on the synthetic sample."
        )
    labels = []
    for video in ids:
        label_path = root / "labels" / f"{video}.yaml"
        if not label_path.is_file():
            raise EvalError(f"{video} is in the {split} split but has no label file.")
        if not (root / "consent" / f"{video}.yaml").is_file():
            raise EvalError(f"{video} has no consent record. It must not be evaluated.")
        label = _yaml(label_path)
        if label["videoId"] != video or label["labeler"] == label["reviewer"]:
            raise EvalError(f"{video}: wrong videoId, or not reviewed by a second member.")
        labels.append(label)
    return labels
