import json

import pytest

from backend.app.adapters.queue import LocalJobQueue, QueueMessage


def test_body_is_camel_case() -> None:
    assert json.loads(QueueMessage.body("job_01", 1)) == {"jobId": "job_01", "attempt": 1}


def test_body_validation() -> None:
    with pytest.raises(ValueError):
        QueueMessage.body("bad", 1)
    with pytest.raises(ValueError):
        QueueMessage.body("job_01", 0)


def test_local_queue_roundtrip_and_redelivery() -> None:
    q = LocalJobQueue()
    q.enqueue("job_01", 1)
    [m] = q.receive(0)
    assert (m.job_id, m.attempt, m.receive_count) == ("job_01", 1, 1)
    q.nack(m)
    [m2] = q.receive(0)
    assert m2.receive_count == 2
    q.ack(m2)
    assert q.receive(0) == []
