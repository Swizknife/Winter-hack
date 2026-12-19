"""SQS implementation of the JobQueue port (INTEGRATION_CONTRACT §8.1). Owner: M4."""

from __future__ import annotations

from typing import Any

from backend.app.adapters.aws.clients import client
from backend.app.adapters.queue import QueueMessage
from backend.app.core.logging import get_logger
from backend.app.core.settings import Settings

_log = get_logger(__name__)


class SqsJobQueue:
    def __init__(self, settings: Settings, sqs: Any | None = None) -> None:
        if not settings.jobs_queue_url:
            raise ValueError("JOBS_QUEUE_URL is not set")
        self._url = settings.jobs_queue_url
        self._sqs = sqs or client("sqs", settings)

    def enqueue(self, job_id: str, attempt: int) -> None:
        self._sqs.send_message(QueueUrl=self._url, MessageBody=QueueMessage.body(job_id, attempt))

    def receive(self, wait_s: int) -> list[QueueMessage]:
        resp = self._sqs.receive_message(
            QueueUrl=self._url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=min(max(wait_s, 0), 20),
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        )
        out: list[QueueMessage] = []
        for m in resp.get("Messages", []):
            count = int(m.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
            try:
                out.append(QueueMessage.from_body(m["Body"], m["ReceiptHandle"], count))
            except (KeyError, ValueError):
                # Malformed body: never retry it forever. Leave it for SQS → DLQ (maxReceive 3).
                _log.warning("malformed queue message", extra={"receive_count": count})
        return out

    def extend(self, msg: QueueMessage, visibility_s: int) -> None:
        self._sqs.change_message_visibility(
            QueueUrl=self._url, ReceiptHandle=msg.receipt_handle, VisibilityTimeout=visibility_s
        )

    def ack(self, msg: QueueMessage) -> None:
        self._sqs.delete_message(QueueUrl=self._url, ReceiptHandle=msg.receipt_handle)
