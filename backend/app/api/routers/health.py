"""/healthz (liveness) and /readyz (dependencies), mounted at the root. Owner: M2."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from backend.app.adapters.aws.clients import client
from backend.app.api.deps import get_settings
from backend.app.core.logging import get_logger
from backend.app.core.settings import QueueMode, Settings

router = APIRouter(tags=["health"])
log = get_logger("andaaz.health")

CHECK_TIMEOUT_S = 2.0


@router.get("/healthz", summary="Liveness")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


def _build_checks(settings: Settings) -> dict[str, Callable[[], Any]]:
    """Clients are created here, on the event-loop thread (boto3 sessions are not thread-safe
    to build from); the blocking calls themselves run in worker threads."""
    ddb = client("dynamodb", settings)
    s3 = client("s3", settings)
    checks: dict[str, Callable[[], Any]] = {
        "dynamodb": lambda: ddb.describe_table(TableName=settings.table_name),
        "s3": lambda: s3.head_bucket(Bucket=settings.recipe_bucket),
    }
    if settings.queue_mode is QueueMode.SQS:
        sqs = client("sqs", settings)
        checks["sqs"] = lambda: sqs.get_queue_attributes(
            QueueUrl=settings.jobs_queue_url, AttributeNames=["QueueArn"]
        )
    return checks


async def _run(name: str, call: Callable[[], Any]) -> tuple[str, bool]:
    try:
        await asyncio.wait_for(asyncio.to_thread(call), timeout=CHECK_TIMEOUT_S)
        return name, True
    except Exception as exc:
        # Class name only: AWS messages can contain ARNs and resource names.
        log.warning(
            "readiness check failed", extra={"dependency": name, "exc_type": type(exc).__name__}
        )
        return name, False


@router.get("/readyz", summary="Readiness", response_model=None)
async def readyz(settings: Annotated[Settings, Depends(get_settings)]) -> JSONResponse:
    try:
        checks = _build_checks(settings)
    except Exception as exc:
        log.warning("readiness setup failed", extra={"exc_type": type(exc).__name__})
        return JSONResponse({"status": "unavailable", "failing": ["aws-config"]}, status_code=503)

    results = await asyncio.gather(*(_run(n, c) for n, c in checks.items()))
    failing = sorted(n for n, ok in results if not ok)
    if failing:
        return JSONResponse({"status": "unavailable", "failing": failing}, status_code=503)
    return JSONResponse({"status": "ready", "checked": sorted(checks)})
