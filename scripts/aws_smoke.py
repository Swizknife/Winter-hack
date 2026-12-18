#!/usr/bin/env python3
"""G1 smoke test against real AWS (DEPLOYMENT.md §2.4). Owner: M4.

Prints one PASS/FAIL/SKIP line per check. Never prints credentials, URLs or content.

    uv run python scripts/aws_smoke.py --profile andaaz-dev [--clip path/to/5s_hi.mp4]
"""

from __future__ import annotations

import argparse
import struct
import sys
import time
import uuid
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.adapters.aws.clients import client  # noqa: E402
from backend.app.core.settings import Settings  # noqa: E402

Check = Callable[[Settings], str]


def tiny_png(size: int = 32) -> bytes:
    """A small solid-colour PNG, generated in code (no image files in git)."""
    raw = b"".join(b"\x00" + b"\xe0\x70\x20" * size for _ in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def check_sts(s: Settings) -> str:
    ident = client("sts", s).get_caller_identity()
    return f"account …{ident['Account'][-4:]}"


def check_s3(s: Settings) -> str:
    s3 = client("s3", s)
    key = f"jobs/smoke/{uuid.uuid4().hex}.txt"
    s3.put_object(Bucket=s.recipe_bucket, Key=key, Body=b"smoke")
    body = s3.get_object(Bucket=s.recipe_bucket, Key=key)["Body"].read()
    s3.delete_object(Bucket=s.recipe_bucket, Key=key)
    if body != b"smoke":
        raise RuntimeError("read-back mismatch")
    return "put/get/delete under jobs/smoke/"


def check_dynamodb(s: Settings) -> str:
    table = client("dynamodb", s).describe_table(TableName=s.table_name)["Table"]
    gsis = {g["IndexName"] for g in table.get("GlobalSecondaryIndexes", [])}
    if "GSI1" not in gsis:
        raise RuntimeError("GSI1 missing")
    return f"table {table['TableStatus']}, GSI1 present"


def check_sqs(s: Settings) -> str:
    if not s.jobs_queue_url:
        raise RuntimeError("JOBS_QUEUE_URL not set")
    sqs = client("sqs", s)
    marker = uuid.uuid4().hex
    sqs.send_message(QueueUrl=s.jobs_queue_url, MessageBody=f'{{"smoke":"{marker}"}}')
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        resp = sqs.receive_message(
            QueueUrl=s.jobs_queue_url, WaitTimeSeconds=5, MaxNumberOfMessages=10
        )
        for m in resp.get("Messages", []):
            if marker in m["Body"]:
                sqs.delete_message(QueueUrl=s.jobs_queue_url, ReceiptHandle=m["ReceiptHandle"])
                return "send/receive/delete"
    raise RuntimeError("message not received within 30 s (is a worker consuming the queue?)")


def check_bedrock_vision(s: Settings) -> str:
    if not s.vision_model_id:
        return "SKIP: VISION_MODEL_ID not set"
    resp = client("bedrock-runtime", s).converse(
        modelId=s.vision_model_id,
        messages=[
            {
                "role": "user",
                "content": [
                    {"image": {"format": "png", "source": {"bytes": tiny_png()}}},
                    {"text": "Reply with one word: the main colour of this image."},
                ],
            }
        ],
        inferenceConfig={"maxTokens": 20},
    )
    usage = resp.get("usage", {})
    return f"converse ok, tokens in={usage.get('inputTokens')} out={usage.get('outputTokens')}"


def check_transcribe(s: Settings, clip: Path | None) -> str:
    if clip is None:
        return "SKIP: pass --clip <5 s hi-IN mp4> to test Transcribe"
    s3, tr = client("s3", s), client("transcribe", s)
    job = f"andaaz-smoke-{uuid.uuid4().hex[:12]}"
    key = f"jobs/smoke/{job}{clip.suffix}"
    s3.upload_file(str(clip), s.recipe_bucket, key)
    try:
        tr.start_transcription_job(
            TranscriptionJobName=job,
            Media={"MediaFileUri": f"s3://{s.recipe_bucket}/{key}"},
            LanguageCode="hi-IN",
            OutputBucketName=s.recipe_bucket,
            OutputKey=f"jobs/smoke/{job}.json",
        )
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            status = tr.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"][
                "TranscriptionJobStatus"
            ]
            if status in {"COMPLETED", "FAILED"}:
                break
            time.sleep(5)
        if status != "COMPLETED":
            raise RuntimeError(f"transcription {status}")
        return "hi-IN job COMPLETED"
    finally:
        for k in (key, f"jobs/smoke/{job}.json"):
            s3.delete_object(Bucket=s.recipe_bucket, Key=k)


def run(settings: Settings, clip: Path | None) -> int:
    checks: list[tuple[str, Callable[[], str]]] = [
        ("sts identity", lambda: check_sts(settings)),
        ("s3 bucket", lambda: check_s3(settings)),
        ("dynamodb table", lambda: check_dynamodb(settings)),
        ("sqs queue", lambda: check_sqs(settings)),
        ("bedrock vision", lambda: check_bedrock_vision(settings)),
        ("transcribe", lambda: check_transcribe(settings, clip)),
    ]
    failed = 0
    for name, fn in checks:
        try:
            detail = fn()
            status = "SKIP" if detail.startswith("SKIP") else "PASS"
            detail = detail.removeprefix("SKIP: ")
        except Exception as exc:  # report every check; never stop at the first failure
            status, detail = "FAIL", type(exc).__name__ + _code(exc)
            failed += 1
        print(f"{status:4}  {name:16} {detail}")
    return 1 if failed else 0


def _code(exc: Exception) -> str:
    resp: Any = getattr(exc, "response", None)
    code = resp.get("Error", {}).get("Code") if isinstance(resp, dict) else None
    return f" ({code})" if code else f": {exc}"[:120]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", help="AWS SSO profile (overrides AWS_PROFILE)")
    parser.add_argument("--clip", type=Path, help="short hi-IN clip for the Transcribe check")
    args = parser.parse_args(argv)
    overrides: dict[str, Any] = {"pipeline_mode": "fixture", "queue_mode": "local"}
    if args.profile:
        overrides["aws_profile"] = args.profile
    # Bucket/table/queue/model IDs come from .env; modes are forced so fail-fast checks
    # for unrelated settings never block the smoke test.
    return run(Settings(**overrides), args.clip)


if __name__ == "__main__":
    sys.exit(main())
