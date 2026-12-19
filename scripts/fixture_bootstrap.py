#!/usr/bin/env python3
"""Create the fixture-mode resources in moto-server (docker-compose.fixture.yml). Owner: M4.

Mirrors infra/terraform (bucket + CORS, table + GSI1 + TTL, queue + DLQ redrive) so code paths
match real AWS. Idempotent: safe to run on every `compose up`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from botocore.exceptions import ClientError  # noqa: E402

from backend.app.adapters.aws.clients import client  # noqa: E402
from backend.app.core.settings import PipelineMode, Settings  # noqa: E402


def queue_name(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def bootstrap(s: Settings) -> None:
    s3, ddb, sqs = client("s3", s), client("dynamodb", s), client("sqs", s)

    try:
        s3.create_bucket(Bucket=s.recipe_bucket)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
            raise
    s3.put_bucket_cors(
        Bucket=s.recipe_bucket,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedMethods": ["PUT", "GET", "HEAD"],
                    "AllowedOrigins": [s.app_origin],
                    "AllowedHeaders": ["content-type"],
                    "ExposeHeaders": ["ETag"],
                    "MaxAgeSeconds": 600,
                }
            ]
        },
    )

    try:
        ddb.create_table(
            TableName=s.table_name,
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
            TableName=s.table_name,
            TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttl"},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ResourceInUseException":
            raise

    if not s.jobs_queue_url or not s.jobs_dlq_url:
        raise SystemExit("JOBS_QUEUE_URL and JOBS_DLQ_URL must be set")
    dlq_url = sqs.create_queue(QueueName=queue_name(s.jobs_dlq_url))["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"][
        "QueueArn"
    ]
    sqs.create_queue(
        QueueName=queue_name(s.jobs_queue_url),
        Attributes={
            "VisibilityTimeout": "900",
            "ReceiveMessageWaitTimeSeconds": "20",
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "3"}),
        },
    )
    print("fixture resources ready")


if __name__ == "__main__":
    # Only bucket/table/queue names are needed here, so AI model settings never block it.
    bootstrap(Settings(pipeline_mode=PipelineMode.FIXTURE))
