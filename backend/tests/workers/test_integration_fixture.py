"""G2 check: one job through all three members' real code, on fake AWS (moto).

M2's DynamoDB repository + M4's S3 adapter, queue message and Runner + M3's STAGES and
build_context in fixture mode. Only ffmpeg is replaced (FakeFFmpeg plays the fixture frames).
"""

from __future__ import annotations

from typing import Any

import pytest
from moto import mock_aws

from backend.app.adapters.aws.clients import client
from backend.app.adapters.factory import make_object_store
from backend.app.adapters.queue import LocalJobQueue, QueueMessage
from backend.app.contracts.enums import JobStatus, StageName, StageState
from backend.app.contracts.models import Job
from backend.app.pipeline import keys
from backend.app.pipeline.fakes import FakeFFmpeg
from backend.app.pipeline.stages import STAGES, build_context
from backend.app.repositories.jobs import make_job_repository
from backend.app.workers.runner import Outcome, Runner
from backend.tests.pipeline.awskit import fixture, fixture_settings, recorded_video
from scripts.fixture_bootstrap import bootstrap

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
QUEUE = "https://sqs.us-east-1.amazonaws.com/123456789012/andaaz-test-jobs"


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Any:
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        yield


def test_one_job_runs_end_to_end_on_all_members_code(aws: Any) -> None:
    settings = fixture_settings(
        jobs_table="andaaz-test",
        queue_mode="sqs",
        jobs_queue_url=QUEUE,
        jobs_dlq_url=QUEUE + "-dlq",
    )
    bootstrap(settings)  # same bucket, table + GSI1 + TTL and queues as infra/terraform
    repo = make_job_repository(settings)
    store = make_object_store(settings)

    job = Job.model_validate({**fixture("job_queued.json"), "id": JOB})
    repo.create(job, "owner-hash-1")
    # the browser's presigned PUT, done directly
    client("s3", settings).put_object(
        Bucket=settings.recipe_bucket,
        Key=keys.source_key(JOB, "video/mp4"),
        Body=b"an uploaded video",
        ContentType="video/mp4",
    )

    runner = Runner(
        repo=repo,
        queue=LocalJobQueue(),
        store=store,
        stages=STAGES,
        context_factory=build_context(
            settings, store=store, repository=repo, media_runner=FakeFFmpeg(recorded_video())
        ),
        worker_id="w-int",
        lease_s=300,
        heartbeat_s=60,
        max_attempts=3,
        sleep=lambda _s: None,
    )
    outcome = runner.handle(QueueMessage(JOB, 1, "h1", 1))

    assert outcome is Outcome.FINISHED
    done = repo.get(JOB)
    assert done is not None
    assert done.status in {JobStatus.NEEDS_REVIEW, JobStatus.READY}
    assert done.error is None
    assert {n for n, i in done.stage_progress.items() if i.state is StageState.DONE} == set(
        StageName
    )
    recipe = repo.get_recipe(JOB)
    assert recipe is not None and recipe.ingredients and recipe.steps
