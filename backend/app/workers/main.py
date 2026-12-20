"""Worker process entry point: `python -m backend.app.workers.main`. Owner: M4.

Long-polls the queue and hands each message to the Runner. SIGTERM/SIGINT → drain: the
current job stops at its next stage boundary and is left for another attempt (the lease
expires and SQS redelivers), so `docker compose stop` (60 s grace) never corrupts a job.
"""

from __future__ import annotations

import os
import signal
import socket
import uuid
from types import FrameType
from typing import Any

from backend.app.adapters.factory import make_job_queue, make_object_store
from backend.app.core.logging import configure_logging, get_logger
from backend.app.core.settings import Settings, get_settings
from backend.app.workers.runner import ContextFactory, Runner

log = get_logger("andaaz.worker")


def worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def load_dependencies(settings: Settings) -> tuple[Any, Any, ContextFactory]:
    """Wire M2's JobRepository and M3's STAGES + StageContext factory.

    These modules are merged at G2. Until then this raises a clear error instead of
    running with fake behaviour in a real deployment.
    """
    try:
        from backend.app.pipeline.stages import STAGES, build_context  # type: ignore[import-not-found,unused-ignore]
        from backend.app.repositories.jobs import make_job_repository  # type: ignore[import-not-found,unused-ignore]
    except ImportError as exc:
        raise SystemExit(
            "worker needs backend.app.repositories.jobs (M2) and backend.app.pipeline.stages (M3); "
            f"not merged yet: {exc.name}"
        ) from None
    return make_job_repository(settings), STAGES, build_context(settings)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    repo, stages, context_factory = load_dependencies(settings)
    queue = make_job_queue(settings)
    runner = Runner(
        repo=repo,
        queue=queue,
        store=make_object_store(settings),
        stages=stages,
        context_factory=context_factory,
        worker_id=worker_id(),
        lease_s=settings.lease_s,
        heartbeat_s=settings.heartbeat_s,
        max_attempts=settings.max_attempts,
    )

    def _drain(signum: int, _frame: FrameType | None) -> None:
        log.info("drain requested", extra={"signal": signum})
        runner.draining.set()

    signal.signal(signal.SIGTERM, _drain)
    signal.signal(signal.SIGINT, _drain)
    log.info("worker started", extra={"queue_mode": settings.queue_mode.value})
    while not runner.draining.is_set():
        for msg in queue.receive(20):
            runner.handle(msg)
            if runner.draining.is_set():
                break
    log.info("worker stopped")


if __name__ == "__main__":
    main()
