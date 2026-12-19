import time
from collections.abc import Iterator

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from backend.app.api.routers import health
from backend.app.core.settings import Settings
from backend.app.main import create_app

pytestmark = pytest.mark.integration


def test_healthz_needs_no_dependencies(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="andaaz-test-bucket")
        boto3.client("dynamodb", region_name="us-east-1").create_table(
            TableName="andaaz-test",
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        url = boto3.client("sqs", region_name="us-east-1").create_queue(QueueName="q")["QueueUrl"]
        yield Settings(  # type: ignore[call-arg]
            _env_file=None,
            pipeline_mode="fixture",
            queue_mode="sqs",
            recipe_bucket="andaaz-test-bucket",
            jobs_table="andaaz-test",
            jobs_queue_url=url,
        )


def ready(settings: Settings):  # type: ignore[no-untyped-def]
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        return c.get("/readyz")


def test_readyz_ok_checks_dynamodb_s3_and_sqs(aws: Settings) -> None:
    r = ready(aws)
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "checked": ["dynamodb", "s3", "sqs"]}


def test_readyz_skips_sqs_in_local_queue_mode(aws: Settings) -> None:
    local = aws.model_copy(update={"queue_mode": "local", "jobs_queue_url": None})
    assert ready(local).json()["checked"] == ["dynamodb", "s3"]


def test_readyz_names_failing_dependencies_only(aws: Settings) -> None:
    broken = aws.model_copy(update={"jobs_table": "missing-table", "recipe_bucket": "no-bucket"})
    r = ready(broken)
    assert r.status_code == 503
    assert r.json() == {"status": "unavailable", "failing": ["dynamodb", "s3"]}
    assert "missing-table" not in r.text and "no-bucket" not in r.text


def test_readyz_times_out_a_slow_dependency(aws: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "CHECK_TIMEOUT_S", 0.05)
    monkeypatch.setattr(health, "_build_checks", lambda s: {"s3": lambda: time.sleep(0.5)})
    r = ready(aws)
    assert r.status_code == 503 and r.json()["failing"] == ["s3"]


def test_readyz_reports_setup_failure_without_details(
    aws: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_s: Settings) -> None:
        raise RuntimeError("profile 'prod-admin' not found")

    monkeypatch.setattr(health, "_build_checks", boom)
    r = ready(aws)
    assert r.status_code == 503 and "prod-admin" not in r.text
