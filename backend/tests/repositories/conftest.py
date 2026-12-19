"""moto table that mirrors infra/terraform/dynamodb.tf exactly (keys, GSI1 projection ALL, TTL)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from moto import mock_aws

from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.contracts.enums import RecipeAuthor, StageName, StageState, ValidationStatus
from backend.app.contracts.models import (
    Consent,
    Job,
    MediaInfo,
    Recipe,
    RecipeValidation,
    StageInfo,
)
from backend.app.core.settings import Settings
from backend.app.repositories.jobs import DynamoJobRepository

TABLE = "andaaz-test"
BUCKET = "andaaz-test-bucket"
OWNER = "a" * 64
OTHER = "b" * 64


def create_table(ddb: Any, name: str = TABLE) -> None:
    """Keep aligned with infra/terraform/dynamodb.tf (M4 reviews)."""
    ddb.create_table(
        TableName=name,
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
    ddb.update_time_to_live(
        TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttl"}
    )


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, Any]]:
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        ddb = boto3.client("dynamodb", region_name="us-east-1")
        s3 = boto3.client("s3", region_name="us-east-1")
        create_table(ddb)
        s3.create_bucket(Bucket=BUCKET)
        yield ddb, s3


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        pipeline_mode="fixture",
        queue_mode="local",
        recipe_bucket=BUCKET,
        jobs_table=TABLE,
    )


@pytest.fixture
def repo(aws: tuple[Any, Any], settings: Settings) -> DynamoJobRepository:
    ddb, s3 = aws
    return DynamoJobRepository(settings, ddb=ddb, store=S3ObjectStore(settings, s3))


def make_job(n: int = 1, created_at: str = "2026-12-19T10:00:00.000Z") -> Job:
    pending = StageInfo(state=StageState.PENDING, started_at=None, finished_at=None, detail=None)
    return Job(
        id=f"job_{n:026d}",
        status="CREATED",  # type: ignore[arg-type]
        stage_progress={s: pending for s in StageName},
        error=None,
        attempts=0,
        created_at=created_at,
        updated_at=created_at,
        current_recipe_version=None,
        consent=Consent(given=True, at=created_at, version="2026-12-v1"),
        media=MediaInfo(
            filename="halwa.mp4",
            content_type="video/mp4",
            size_bytes=1000,
            duration_s=None,
            video_codec=None,
            audio_codec=None,
        ),
    )


def make_recipe(job_id: str, version: int, description: str | None = None) -> Recipe:
    return Recipe(
        recipe_id="rcp_" + job_id[4:],
        job_id=job_id,
        version=version,
        parent_version=version - 1 if version > 1 else None,
        title="Gajar ka halwa",
        title_original=None,
        description=description,
        servings=None,
        ingredients=[],
        steps=[],
        clarifications=[],
        validation=RecipeValidation(
            status=ValidationStatus.PASSED, issues=[], validator_version="test"
        ),
        created_by=RecipeAuthor.PIPELINE if version == 1 else RecipeAuthor.USER,
        change_summary=None if version == 1 else f"v{version}",
        created_at="2026-12-19T10:05:00.000Z",
    )
