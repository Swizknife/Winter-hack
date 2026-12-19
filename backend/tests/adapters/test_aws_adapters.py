from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from backend.app.adapters.aws.clients import client
from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.adapters.aws.sqs import SqsJobQueue
from backend.app.core.settings import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="andaaz-test-bucket")
        sqs = boto3.client("sqs", region_name="us-east-1")
        url = sqs.create_queue(QueueName="andaaz-test-jobs")["QueueUrl"]
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            pipeline_mode="fixture",
            queue_mode="sqs",
            recipe_bucket="andaaz-test-bucket",
            jobs_queue_url=url,
        )
        yield settings, s3, sqs


def test_object_store(aws, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    settings, s3, _ = aws
    store = S3ObjectStore(settings, client("s3", settings))  # factory → SigV4
    store.put_json("jobs/job_01/artifacts/a.json", {"x": "गाजर"})
    assert store.get_json("jobs/job_01/artifacts/a.json") == {"x": "गाजर"}
    f = tmp_path / "f.jpg"
    f.write_bytes(b"jpg")
    store.put_file("jobs/job_01/frames/f-000000.jpg", f, "image/jpeg")
    assert store.exists("jobs/job_01/frames/f-000000.jpg")
    assert store.head("jobs/job_01/missing") is None
    store.download("jobs/job_01/frames/f-000000.jpg", tmp_path / "out" / "f.jpg")
    assert (tmp_path / "out" / "f.jpg").read_bytes() == b"jpg"
    put = store.presign_put("jobs/job_01/source/original.mp4", "video/mp4", 600)
    get = store.presign_get("jobs/job_01/source/original.mp4", 600)
    assert "X-Amz-Signature" in put and "X-Amz-Signature" in get
    store.put_json("jobs/job_02/artifacts/b.json", {})
    assert store.delete_prefix("jobs/job_01/") == 2
    assert store.exists("jobs/job_02/artifacts/b.json")
    with pytest.raises(ValueError):
        store.delete_prefix("jobs")


def test_sqs_queue(aws) -> None:  # type: ignore[no-untyped-def]
    settings, _, sqs = aws
    q = SqsJobQueue(settings, sqs)
    q.enqueue("job_01", 1)
    [m] = q.receive(1)
    assert (m.job_id, m.attempt, m.receive_count) == ("job_01", 1, 1)
    q.extend(m, 900)
    q.ack(m)
    assert q.receive(0) == []
