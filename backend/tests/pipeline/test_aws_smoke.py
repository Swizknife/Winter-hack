"""One short clip through the whole pipeline on real AWS (docs/AI_PIPELINE.md §6).

    SMOKE_CLIP=/path/to/clip.mp4 uv run pytest -m aws backend/tests/pipeline/test_aws_smoke.py -s

It needs AWS credentials, ``.env`` with PIPELINE_MODE=aws and the model IDs, and FFmpeg. Use a clip
that you recorded yourself for this, 30 s or longer, with the consent of everyone in it: it is sent
to your own bucket, Amazon Transcribe and Amazon Bedrock. The job's files are deleted at the end. It
costs about as much as one video (docs/COST_MODEL.md).

Only counts are printed, never what was said or seen.
"""

# ruff: noqa: E402 - without boto3 this file is skipped
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("boto3")

from pydantic import ValidationError
from ulid import ULID

from backend.app.adapters.factory import make_object_store
from backend.app.contracts.models import Job, Recipe
from backend.app.core.logging import JobLogger
from backend.app.core.settings import PipelineMode, Settings
from backend.app.pipeline import keys
from backend.app.pipeline.fakes import MemoryRecipes
from backend.app.pipeline.stages import STAGES, build_context

pytestmark = pytest.mark.aws
JOB = Path(__file__).resolve().parents[3] / "contracts/fixtures/gajar_ka_halwa/job_queued.json"


def test_a_real_clip_becomes_a_recipe(tmp_path: Path) -> None:
    clip = os.environ.get("SMOKE_CLIP")
    if not clip:
        pytest.skip("SMOKE_CLIP is not set")
    try:
        settings = Settings()
    except ValidationError:
        pytest.skip("there is no complete .env")
    if settings.pipeline_mode is not PipelineMode.AWS:
        pytest.skip("PIPELINE_MODE is not aws")
    store, recipes = make_object_store(settings), MemoryRecipes()
    job_id = f"job_{str(ULID()).lower()}"
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    job = Job.model_validate(
        {
            **json.loads(JOB.read_text(encoding="utf-8")),
            "id": job_id,
            "consent": {"given": True, "at": now, "version": "smoke-test"},
        }
    )
    try:
        kind = job.media.content_type
        store.put_file(keys.source_key(job_id, kind), Path(clip), kind)
        make = build_context(settings, store=store, repository=recipes)
        ctx = make(job, tmp_path, JobLogger(job_id), lambda: False)
        for name, _status, run in STAGES:
            result = run(ctx)
            print(f"{name.value}: {dict(result.metrics)}")
        recipe = recipes.get_recipe(job_id)
        assert isinstance(recipe, Recipe) and recipe.ingredients and recipe.steps
        metrics = store.get_json(keys.metrics_key(job_id))["stages"]
        assert metrics["vision"]["tokens_in"] > 0 and metrics["validate"]["tokens_out"] > 0
    finally:
        store.delete_prefix(f"jobs/{job_id}/")
