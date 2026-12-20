"""Seam types (contract §8): dataclasses are frozen, Protocols are structurally usable."""

import dataclasses
from pathlib import Path

import pytest

from backend.app.contracts.enums import JobStatus, StageName
from backend.app.contracts.ports import (
    JobQueue,
    ObjectStore,
    QueueMessage,
    StageContext,
    StageResult,
)
from backend.app.contracts.state_machine import ALLOWED


def test_queue_message_is_frozen():
    msg = QueueMessage(job_id="job_x", attempt=1, receipt_handle="r")
    with pytest.raises(dataclasses.FrozenInstanceError):
        msg.attempt = 2  # type: ignore[misc]


def test_stage_result_is_frozen():
    r = StageResult(stage=StageName.NORMALIZE, artifact_keys=[], detail="ok", metrics={})
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.detail = "x"  # type: ignore[misc]


def test_stage_context_field_names_match_contract():
    names = [f.name for f in dataclasses.fields(StageContext)]
    assert names == [
        "job",
        "store",
        "transcriber",
        "vision",
        "text_model",
        "embedder",
        "settings",
        "workdir",
        "budget",
        "log",
        "cancelled",
    ]


def test_in_memory_queue_satisfies_protocol_structurally():
    class MemQueue:
        def __init__(self) -> None:
            self.items: list[QueueMessage] = []

        def enqueue(self, job_id: str, attempt: int) -> None:
            self.items.append(QueueMessage(job_id, attempt, f"h{len(self.items)}"))

        def receive(self, wait_s: int) -> list[QueueMessage]:
            return list(self.items)

        def extend(self, msg: QueueMessage, visibility_s: int) -> None: ...

        def ack(self, msg: QueueMessage) -> None:
            self.items.remove(msg)

    q: JobQueue = MemQueue()
    q.enqueue("job_x", 1)
    (m,) = q.receive(0)
    q.ack(m)
    assert q.receive(0) == []


def test_object_store_protocol_lists_the_contract_methods():
    expected = {
        "put_json",
        "get_json",
        "put_file",
        "download",
        "exists",
        "head",
        "presign_put",
        "presign_get",
        "delete_prefix",
    }
    assert expected <= set(dir(ObjectStore))
    assert Path and JobStatus and ALLOWED  # imports exercised
