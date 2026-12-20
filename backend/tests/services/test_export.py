"""Exporters and the Transcribe cleaner (handoff M2.8)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

from backend.app.contracts.models import Evidence, EvidenceBundle, Recipe
from backend.app.export.json_export import export_json
from backend.app.export.markdown_export import export_markdown, timestamp
from backend.app.services.deletion import AwsTranscribeCleaner
from backend.app.services.evidence import referenced_evidence_ids
from backend.app.services.recipes import slugify

FIX = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
SNAP = Path(__file__).parent / "snapshots"


def _recipe(name: str = "recipe_v1.json") -> Recipe:
    return Recipe.model_validate(json.loads((FIX / name).read_text()))


def test_markdown_snapshot() -> None:
    assert export_markdown(_recipe()).decode() == (SNAP / "recipe_v1.md").read_text()


def test_markdown_labels_time_links_and_original_text() -> None:
    v1 = export_markdown(_recipe()).decode()
    for label in ("(observed)", "(estimated)", "(unknown)"):
        assert label in v1
    assert "[00:05]" in v1 and "[01:50]" in v1
    assert "पहले 500 gram गाजर लो" in v1  # the cook's words are kept
    assert "## Still to confirm" in v1
    v2 = export_markdown(_recipe("recipe_v2.json")).decode()
    assert "1 tbsp — “थोड़ा सा” (confirmed by you)" in v2
    assert "## Still to confirm" not in v2


def test_json_export_validates_and_has_no_urls() -> None:
    recipe = _recipe()
    bundle = EvidenceBundle.model_validate(json.loads((FIX / "evidence_bundle.json").read_text()))
    wanted = referenced_evidence_ids(recipe)
    evidence = [e for e in bundle.evidence if e.id in wanted]
    raw = export_json(recipe, evidence)
    doc = json.loads(raw)
    assert Recipe.model_validate(doc["recipe"]) == recipe
    assert [Evidence.model_validate(e) for e in doc["evidence"]] == evidence
    assert set(doc["provenanceLegend"]["quantityStatus"]) == {
        "observed",
        "estimated",
        "confirmed",
        "unknown",
    }
    assert "http" not in raw.decode()


@pytest.mark.parametrize(
    ("seconds", "text"), [(0.0, "[00:00]"), (35.9, "[00:35]"), (136.4, "[02:16]")]
)
def test_timestamp(seconds: float, text: str) -> None:
    assert timestamp(seconds) == text


@pytest.mark.parametrize(
    ("title", "slug"),
    [("Dadi's Gajar Ka Halwa", "dadi-s-gajar-ka-halwa"), ("गाजर", "recipe"), ("", "recipe")],
)
def test_slugify(title: str, slug: str) -> None:
    assert slugify(title) == slug


class _Transcribe:
    def __init__(self, missing: set[str], fail: bool = False) -> None:
        self.missing, self.fail, self.deleted = missing, fail, []  # type: ignore[var-annotated]

    def delete_transcription_job(self, TranscriptionJobName: str) -> None:  # noqa: N803
        if self.fail:
            raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "Delete")
        if TranscriptionJobName in self.missing:
            raise ClientError({"Error": {"Code": "BadRequestException"}}, "Delete")
        self.deleted.append(TranscriptionJobName)


def test_transcribe_cleaner_deletes_every_attempt(settings: Any = None) -> None:
    job_id = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
    fake = _Transcribe(missing={f"andaaz-{job_id}-a2"})
    AwsTranscribeCleaner(settings, transcribe=fake).delete(job_id, 3)  # type: ignore[arg-type]
    assert fake.deleted == [f"andaaz-{job_id}-a1", f"andaaz-{job_id}-a3"]
    AwsTranscribeCleaner(settings, transcribe=fake).delete(job_id, 0)  # never started: a1 only
    with pytest.raises(ClientError):
        AwsTranscribeCleaner(settings, transcribe=_Transcribe(set(), fail=True)).delete(job_id, 1)  # type: ignore[arg-type]
