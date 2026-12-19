import importlib.util
import json
from pathlib import Path
from types import ModuleType

import boto3
import pytest
from moto import mock_aws

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[3] / "scripts"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dlq = load("dlq_inspect")
eb = load("empty_bucket")


@pytest.fixture(autouse=True)
def creds(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t"}.items():
        monkeypatch.setenv(k, v)


def test_dlq_peek_and_redrive() -> None:
    with mock_aws():
        sqs = boto3.client("sqs", region_name="us-east-1")
        q = sqs.create_queue(QueueName="jobs")["QueueUrl"]
        d = sqs.create_queue(QueueName="dlq")["QueueUrl"]
        sqs.send_message(QueueUrl=d, MessageBody=json.dumps({"jobId": "job_A", "attempt": 1}))
        sqs.send_message(QueueUrl=d, MessageBody="not json")
        assert sorted(str(j) for j, _ in dlq.peek(sqs, d, visibility_s=0)) == ["None", "job_A"]
        assert sum(dlq.depth(sqs, d)) == 2
        assert dlq.redrive(sqs, q, d, "job_A") is True
        body = sqs.receive_message(QueueUrl=q)["Messages"][0]["Body"]
        assert json.loads(body) == {"jobId": "job_A", "attempt": 1}
        assert dlq.redrive(sqs, q, d, "job_missing") is False


def test_empty_bucket_dry_run_then_delete() -> None:
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="andaaz-test-1")
        for i in range(3):
            s3.put_object(Bucket="andaaz-test-1", Key=f"jobs/j/{i}", Body=b"x")
        assert eb.empty(s3, "andaaz-test-1", really=False) == 3
        assert s3.list_objects_v2(Bucket="andaaz-test-1")["KeyCount"] == 3
        assert eb.empty(s3, "andaaz-test-1", really=True) == 3
        assert s3.list_objects_v2(Bucket="andaaz-test-1")["KeyCount"] == 0


def test_empty_bucket_refuses_foreign_bucket() -> None:
    with pytest.raises(SystemExit):
        eb.empty(object(), "someone-elses-bucket", really=True)
