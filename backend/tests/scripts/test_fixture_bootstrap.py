import importlib.util
import json
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from backend.app.core.settings import Settings

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "fixture_bootstrap.py"
_spec = importlib.util.spec_from_file_location("fixture_bootstrap", _PATH)
assert _spec and _spec.loader
fb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fb)

pytestmark = pytest.mark.integration


def test_bootstrap_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in {"AWS_ACCESS_KEY_ID": "fixture", "AWS_SECRET_ACCESS_KEY": "fixture"}.items():
        monkeypatch.setenv(k, v)
    base = "https://sqs.us-east-1.amazonaws.com/123456789012"
    with mock_aws():
        s = Settings(
            _env_file=None,  # type: ignore[call-arg]
            env="test",
            pipeline_mode="fixture",
            queue_mode="sqs",
            recipe_bucket="andaaz-fixture",
            jobs_queue_url=f"{base}/andaaz-test-jobs",
            jobs_dlq_url=f"{base}/andaaz-test-jobs-dlq",
        )
        fb.bootstrap(s)
        fb.bootstrap(s)  # second run must not fail
        sqs = boto3.client("sqs", region_name="us-east-1")
        attrs = sqs.get_queue_attributes(
            QueueUrl=sqs.get_queue_url(QueueName="andaaz-test-jobs")["QueueUrl"],
            AttributeNames=["RedrivePolicy", "VisibilityTimeout"],
        )["Attributes"]
        assert int(json.loads(attrs["RedrivePolicy"])["maxReceiveCount"]) == 3
        assert attrs["VisibilityTimeout"] == "900"
        table = boto3.client("dynamodb", region_name="us-east-1").describe_table(
            TableName="andaaz-test"
        )["Table"]
        assert table["GlobalSecondaryIndexes"][0]["IndexName"] == "GSI1"
        cors = boto3.client("s3", region_name="us-east-1").get_bucket_cors(Bucket="andaaz-fixture")
        assert cors["CORSRules"][0]["AllowedOrigins"] == ["http://localhost:5173"]
