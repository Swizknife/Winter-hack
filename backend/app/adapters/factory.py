"""Build the configured adapters. Owner: M4. M2 and M3 import from here."""

from __future__ import annotations

from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.adapters.aws.sqs import SqsJobQueue
from backend.app.adapters.queue import LocalJobQueue
from backend.app.core.settings import QueueMode, Settings

_local_queue: LocalJobQueue | None = None


def make_object_store(settings: Settings) -> S3ObjectStore:
    return S3ObjectStore(settings)


def make_job_queue(settings: Settings) -> SqsJobQueue | LocalJobQueue:
    global _local_queue
    if settings.queue_mode is QueueMode.LOCAL:
        if _local_queue is None:
            _local_queue = LocalJobQueue()  # shared by API and worker in one process
        return _local_queue
    return SqsJobQueue(settings)
