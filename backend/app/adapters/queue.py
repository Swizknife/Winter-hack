"""Queue message + local in-process JobQueue. Owner: M4.

SQS body (JSON, camelCase on the wire):  {"jobId": "job_<ulid>", "attempt": 1}
`receipt_handle` and `receive_count` come from SQS metadata, never from the body.
"""

from __future__ import annotations

import json
import queue
import threading
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class QueueMessage:
    job_id: str          # body "jobId"
    attempt: int         # body "attempt", 1-based job attempt (Job.attempts at enqueue)
    receipt_handle: str  # SQS ReceiptHandle (local queue: a random id); used by ack/extend
    receive_count: int   # SQS ApproximateReceiveCount; worker fails the job on the 3rd receive

    @staticmethod
    def body(job_id: str, attempt: int) -> str:
        if not job_id.startswith("job_"):
            raise ValueError("job_id must start with 'job_'")
        if attempt < 1:
            raise ValueError("attempt must be >= 1")
        return json.dumps({"jobId": job_id, "attempt": attempt}, separators=(",", ":"))

    @classmethod
    def from_body(cls, body: str, receipt_handle: str, receive_count: int) -> QueueMessage:
        data = json.loads(body)
        job_id, attempt = data["jobId"], int(data["attempt"])
        cls.body(job_id, attempt)  # validate
        return cls(job_id, attempt, receipt_handle, receive_count)


class LocalJobQueue:
    """In-process queue for QUEUE_MODE=local (tests, fixture demo). Not durable."""

    def __init__(self) -> None:
        self._q: queue.Queue[tuple[str, int]] = queue.Queue()
        self._inflight: dict[str, tuple[str, int]] = {}
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def enqueue(self, job_id: str, attempt: int) -> None:
        QueueMessage.body(job_id, attempt)
        self._q.put((job_id, attempt))

    def receive(self, wait_s: int) -> list[QueueMessage]:
        try:
            job_id, attempt = self._q.get(timeout=max(wait_s, 0) or 0.01)
        except queue.Empty:
            return []
        handle = uuid.uuid4().hex
        with self._lock:
            self._counts[job_id] = self._counts.get(job_id, 0) + 1
            self._inflight[handle] = (job_id, attempt)
            count = self._counts[job_id]
        return [QueueMessage(job_id, attempt, handle, count)]

    def extend(self, msg: QueueMessage, visibility_s: int) -> None:
        return None  # nothing becomes visible again in the local queue

    def ack(self, msg: QueueMessage) -> None:
        with self._lock:
            self._inflight.pop(msg.receipt_handle, None)

    def nack(self, msg: QueueMessage) -> None:
        """Test helper: simulate a crash so the message is redelivered."""
        with self._lock:
            item = self._inflight.pop(msg.receipt_handle, None)
        if item:
            self._q.put(item)
