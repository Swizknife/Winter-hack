"""Option C demo path, end to end: browser calls -> M2 API -> SQS -> M4 worker -> M3 stages.

Everything is real except AWS (moto), ffprobe (fake prober) and ffmpeg (FakeFFmpeg plays the
fixture frames). The API and the worker share nothing but S3, DynamoDB and the SQS queue, the
same as the api and worker containers in docker-compose.localstack.yml.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from backend.app.adapters.aws.clients import client
from backend.app.adapters.factory import make_job_queue, make_object_store
from backend.app.core.settings import Settings
from backend.app.main import create_app
from backend.app.pipeline.fakes import FakeFFmpeg
from backend.app.pipeline.stages import STAGES, build_context
from backend.app.repositories.jobs import make_job_repository
from backend.app.services.media_validation import ProbeResult
from backend.app.workers.runner import Outcome, Runner
from backend.tests.pipeline.awskit import fixture_settings, recorded_video
from scripts.fixture_bootstrap import bootstrap

pytestmark = pytest.mark.integration

ORIGIN = "http://localhost:8080"
GOOD = {"Origin": ORIGIN}
QUEUE = "https://sqs.us-east-1.amazonaws.com/123456789012/andaaz-e2e-jobs"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        s = fixture_settings(
            app_origin=ORIGIN,
            jobs_table="andaaz-e2e",
            queue_mode="sqs",
            jobs_queue_url=QUEUE,
            jobs_dlq_url=QUEUE + "-dlq",
        )
        bootstrap(s)
        yield s


def _worker(settings: Settings) -> tuple[Runner, Any]:
    repo, store, queue = (
        make_job_repository(settings),
        make_object_store(settings),
        make_job_queue(settings),
    )
    runner = Runner(
        repo=repo,
        queue=queue,
        store=store,
        stages=STAGES,
        context_factory=build_context(
            settings, store=store, repository=repo, media_runner=FakeFFmpeg(recorded_video())
        ),
        worker_id="w-e2e",
        lease_s=300,
        heartbeat_s=60,
        max_attempts=3,
        sleep=lambda _s: None,
    )
    return runner, queue


def test_upload_to_reviewed_recipe_export_and_delete(settings: Settings) -> None:
    app = create_app(settings)
    app.state.prober = lambda url: ProbeResult(
        duration_s=136.4, video_codec="h264", audio_codec="aac"
    )
    with TestClient(app, raise_server_exceptions=False) as web:
        assert web.post("/api/v1/sessions", headers=GOOD).status_code in {200, 201}

        # 1. create the job and get the presigned upload
        created = web.post(
            "/api/v1/jobs",
            headers=GOOD,
            json={
                "consent": True,
                "consentVersion": "2026-12-v1",
                "filename": "gajar ka halwa.mp4",
                "contentType": "video/mp4",
                "sizeBytes": 5_000,
                "languageHint": "hi-en",
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        job_id = body["job"]["id"]
        assert "X-Amz-Signature" in body["uploadUrl"]

        # 2. the browser's PUT to the presigned URL (done with boto3: moto has no HTTP server)
        client("s3", settings).put_object(
            Bucket=settings.recipe_bucket,
            Key=body["objectKey"],
            Body=b"\0" * 5_000,
            **{k.replace("-", ""): v for k, v in body["uploadHeaders"].items()},
        )

        # 3. start: exactly one SQS message
        started = web.post(f"/api/v1/jobs/{job_id}/start", headers=GOOD)
        assert started.status_code in {200, 202}, started.text

        # 4. the worker container picks it up from SQS and runs every stage
        runner, queue = _worker(settings)
        msgs = queue.receive(0)
        assert [m.job_id for m in msgs] == [job_id]
        assert runner.handle(msgs[0]) is Outcome.FINISHED
        assert queue.receive(0) == []  # acked, nothing left

        # 5. the browser polls the job and reads the recipe with its evidence
        job = web.get(f"/api/v1/jobs/{job_id}", headers=GOOD).json()
        assert job["status"] in {"NEEDS_REVIEW", "READY"}, job
        got = web.get(f"/api/v1/jobs/{job_id}/recipe", headers=GOOD)
        assert got.status_code == 200, got.text
        recipe = got.json()["recipe"]
        assert recipe["ingredients"] and recipe["steps"]
        assert got.json()["evidence"]

        # 6. answer every open clarification with its first option, then finalize
        answers = [
            {
                "clarificationId": c["id"],
                "choice": "option",
                "optionId": c["options"][0]["id"],
                "customQuantity": None,
                "text": None,
            }
            for c in recipe.get("clarifications", [])
            if c.get("status", "open") == "open" and c.get("options")
        ]
        patched = web.patch(
            f"/api/v1/jobs/{job_id}/answers",
            headers=GOOD,
            json={
                "expectedVersion": recipe["version"],
                "answers": answers,
                "edits": [],
                "finalize": True,
            },
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["recipe"]["version"] == recipe["version"] + 1

        # 7. export Markdown
        md = web.get(f"/api/v1/jobs/{job_id}/export?format=md", headers=GOOD)
        assert md.status_code == 200, md.text
        assert md.headers["content-type"].startswith("text/markdown")
        assert "#" in md.text

        # 8. delete removes every object under jobs/<id>/ and the job itself
        deleted = web.delete(f"/api/v1/jobs/{job_id}", headers=GOOD)
        assert deleted.status_code in {200, 202, 204}, deleted.text
        left = client("s3", settings).list_objects_v2(
            Bucket=settings.recipe_bucket, Prefix=f"jobs/{job_id}/"
        )
        assert left.get("KeyCount", 0) == 0
        assert web.get(f"/api/v1/jobs/{job_id}", headers=GOOD).status_code == 404
