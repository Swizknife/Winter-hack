"""Keeps a running job's lease and SQS message alive. Owner: M4."""

from __future__ import annotations

import threading

from backend.app.adapters.queue import QueueMessage
from backend.app.core.logging import JobLogger
from backend.app.workers.deps import JobRepository

VISIBILITY_S = 900  # matches the queue's visibility timeout (infra/terraform/sqs.tf)


class Heartbeat:
    """Every `interval_s`: renew the DynamoDB lease and extend SQS visibility.

    If the lease cannot be renewed (another worker reclaimed it), `lost` is set and the
    runner stops at the next stage boundary.
    """

    def __init__(
        self,
        *,
        repo: JobRepository,
        queue: object,
        msg: QueueMessage,
        worker_id: str,
        lease_s: int,
        interval_s: float,
        log: JobLogger,
    ) -> None:
        self._repo, self._queue, self._msg = repo, queue, msg
        self._worker_id, self._lease_s, self._interval = worker_id, lease_s, interval_s
        self._log = log
        self._stop = threading.Event()
        self.lost = threading.Event()
        self._thread = threading.Thread(target=self._run, name="heartbeat", daemon=True)

    def __enter__(self) -> Heartbeat:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def beat(self) -> None:
        if not self._repo.renew_lease(self._msg.job_id, self._worker_id, self._lease_s):
            self.lost.set()
            self._log.warning("lease lost")
            return
        try:
            self._queue.extend(self._msg, VISIBILITY_S)  # type: ignore[attr-defined]
        except Exception:  # the lease still protects the job; log and keep going
            self._log.exception("visibility extend failed")

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.beat()
            if self.lost.is_set():
                return
