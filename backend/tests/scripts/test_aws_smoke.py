import importlib.util
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from backend.app.core.settings import Settings

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "aws_smoke.py"
_spec = importlib.util.spec_from_file_location("aws_smoke", _PATH)
assert _spec and _spec.loader
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)

pytestmark = pytest.mark.integration


def test_smoke_against_moto(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="andaaz-smoke")
        url = boto3.client("sqs", region_name="us-east-1").create_queue(QueueName="q")["QueueUrl"]
        boto3.client("dynamodb", region_name="us-east-1").create_table(
            TableName="andaaz-test",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": n, "AttributeType": "S"} for n in ("PK", "SK", "GSI1PK", "GSI1SK")
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "GSI1",
                    "KeySchema": [
                        {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                        {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        )
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            pipeline_mode="fixture",
            queue_mode="local",
            recipe_bucket="andaaz-smoke",
            jobs_table="andaaz-test",
            jobs_queue_url=url,
        )
        assert smoke.run(settings, None) == 0
    out = capsys.readouterr().out
    for name in ("sts identity", "s3 bucket", "dynamodb table", "sqs queue"):
        assert any(line.startswith("PASS") and name in line for line in out.splitlines()), out
    assert "SKIP  bedrock vision" in out and "SKIP  transcribe" in out
    assert "amazonaws.com" not in out and "testing" not in out


def test_tiny_png_is_png() -> None:
    assert smoke.tiny_png().startswith(b"\x89PNG")
