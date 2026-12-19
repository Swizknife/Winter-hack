#!/usr/bin/env python3
"""Show queue/DLQ depth and dead-lettered job IDs; optionally redrive one job. Owner: M4.

    uv run python scripts/dlq_inspect.py                 # counts + job IDs in the DLQ
    uv run python scripts/dlq_inspect.py --redrive job_…  # move that job's message back

Prints job IDs and counts only: never message bodies, URLs or credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.adapters.aws.clients import client  # noqa: E402
from backend.app.core.settings import PipelineMode, QueueMode, Settings  # noqa: E402

PEEK_VISIBILITY_S = 30  # messages we only look at reappear in the DLQ after this


def depth(sqs: Any, url: str) -> tuple[int, int]:
    attrs = sqs.get_queue_attributes(
        QueueUrl=url,
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    )["Attributes"]
    return int(attrs["ApproximateNumberOfMessages"]), int(
        attrs["ApproximateNumberOfMessagesNotVisible"]
    )


def _job_id(body: str) -> str | None:
    try:
        value = json.loads(body).get("jobId")
    except (ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def peek(
    sqs: Any, dlq_url: str, max_batches: int = 10, visibility_s: int = PEEK_VISIBILITY_S
) -> list[tuple[str | None, str]]:
    """Return (job_id, receipt_handle) for DLQ messages without deleting them."""
    seen: list[tuple[str | None, str]] = []
    ids: set[str] = set()
    for _ in range(max_batches):
        msgs = sqs.receive_message(
            QueueUrl=dlq_url,
            MaxNumberOfMessages=10,
            WaitTimeSeconds=1,
            VisibilityTimeout=visibility_s,
        ).get("Messages", [])
        fresh = [m for m in msgs if m["MessageId"] not in ids]
        if not fresh:
            break
        ids.update(m["MessageId"] for m in fresh)
        seen += [(_job_id(m["Body"]), m["ReceiptHandle"]) for m in fresh]
    return seen


def redrive(sqs: Any, queue_url: str, dlq_url: str, job_id: str) -> bool:
    for found, handle in peek(sqs, dlq_url):
        if found == job_id:
            sqs.send_message(
                QueueUrl=queue_url,
                MessageBody=json.dumps({"jobId": job_id, "attempt": 1}, separators=(",", ":")),
            )
            sqs.delete_message(QueueUrl=dlq_url, ReceiptHandle=handle)
            return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--redrive", metavar="JOB_ID", help="move this job back to the jobs queue")
    args = parser.parse_args(argv)
    s = Settings(pipeline_mode=PipelineMode.FIXTURE, queue_mode=QueueMode.LOCAL)
    if not s.jobs_queue_url or not s.jobs_dlq_url:
        print("JOBS_QUEUE_URL and JOBS_DLQ_URL must be set")
        return 2
    sqs = client("sqs", s)

    if args.redrive:
        if not args.redrive.startswith("job_"):
            print("job id must start with job_")
            return 2
        ok = redrive(sqs, s.jobs_queue_url, s.jobs_dlq_url, args.redrive)
        print(f"redrive {args.redrive}: {'OK' if ok else 'NOT FOUND in DLQ'}")
        print("note: reset the job to QUEUED with POST /jobs/{id}/retry if it is FAILED")
        return 0 if ok else 1

    for name, url in (("jobs", s.jobs_queue_url), ("dlq", s.jobs_dlq_url)):
        visible, in_flight = depth(sqs, url)
        print(f"{name:5} visible={visible} in_flight={in_flight}")
    ids = sorted({j or "<malformed>" for j, _ in peek(sqs, s.jobs_dlq_url)})
    print(f"dead-lettered jobs: {len(ids)}")
    for job_id in ids:
        print(f"  {job_id}")
    return 1 if ids else 0  # non-zero → release checklist "DLQ empty" fails


if __name__ == "__main__":
    sys.exit(main())
