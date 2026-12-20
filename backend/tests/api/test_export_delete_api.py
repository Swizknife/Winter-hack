"""GET /export and DELETE /jobs/{id} (handoff M2.8)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from backend.app.contracts.enums import JobStatus
from backend.app.contracts.models import Recipe
from backend.app.repositories import keys
from backend.tests.api.test_jobs_api import GOOD, Stack, _created, _other_client, stack
from backend.tests.api.test_recipes_api import JOB_ID, _load, _seed
from backend.tests.repositories.conftest import BUCKET, TABLE

__all__ = ["stack"]
pytestmark = pytest.mark.integration


@dataclass
class FakeCleaner:
    calls: list[tuple[str, int]] = field(default_factory=list)
    fail: bool = False

    def delete(self, job_id: str, attempts: int) -> None:
        if self.fail:
            from botocore.exceptions import ClientError

            raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "Delete")
        self.calls.append((job_id, attempts))


@pytest.fixture
def cleaner(stack: Stack) -> FakeCleaner:
    fake = FakeCleaner()
    stack.app.state.transcribe_cleaner = fake
    return fake


# ---------------------------------------------------------------- export
def test_export_json_and_md(stack: Stack) -> None:
    _seed(stack)
    r = stack.client.get(f"/api/v1/jobs/{JOB_ID}/export")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert (
        r.headers["content-disposition"] == 'attachment; filename="dadi-s-gajar-ka-halwa-v1.json"'
    )
    assert Recipe.model_validate(r.json()["recipe"]).version == 1

    md = stack.client.get(f"/api/v1/jobs/{JOB_ID}/export?format=md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "(estimated)" in md.text and "[00:18]" in md.text
    keys_stored = {
        o["Key"]
        for o in stack.s3.list_objects_v2(Bucket=BUCKET, Prefix=f"jobs/{JOB_ID}/exports/")[
            "Contents"
        ]
    }
    assert keys_stored == {
        f"jobs/{JOB_ID}/exports/recipe_v1.json",
        f"jobs/{JOB_ID}/exports/recipe_v1.md",
    }


def test_export_specific_version_and_errors(stack: Stack) -> None:
    _seed(stack)
    stack.client.patch(
        f"/api/v1/jobs/{JOB_ID}/answers", json=_load("answers_c01_tbsp.json"), headers=GOOD
    )
    r = stack.client.get(f"/api/v1/jobs/{JOB_ID}/export?version=1&format=md")
    assert "-v1.md" in r.headers["content-disposition"] and "(estimated)" in r.text
    assert stack.client.get(f"/api/v1/jobs/{JOB_ID}/export?format=pdf").status_code == 400
    assert stack.client.get(f"/api/v1/jobs/{JOB_ID}/export?version=9").status_code == 404


def test_export_failure_is_export_failed(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(stack)

    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("s3 down")

    monkeypatch.setattr(stack.app.state.object_store, "put_file", boom)
    r = stack.client.get(f"/api/v1/jobs/{JOB_ID}/export")
    assert r.status_code == 500
    err = r.json()["error"]
    assert err["code"] == "export_failed" and err["retryable"] is True


def test_export_before_recipe_is_409(stack: Stack) -> None:
    job_id, _ = _created(stack)
    assert stack.client.get(f"/api/v1/jobs/{job_id}/export").status_code == 409


# ---------------------------------------------------------------- delete
def _items(stack: Stack, job_id: str) -> int:
    ddb = stack.repo._ddb
    resp = ddb.query(
        TableName=TABLE,
        KeyConditionExpression="PK = :pk",
        ExpressionAttributeValues={":pk": {"S": keys.job_pk(job_id)}},
    )
    return int(resp["Count"])


def _objects(stack: Stack, prefix: str) -> int:
    return int(stack.s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix)["KeyCount"])


def test_delete_removes_everything(stack: Stack, cleaner: FakeCleaner) -> None:
    _seed(stack)
    stack.client.patch(
        f"/api/v1/jobs/{JOB_ID}/answers", json=_load("answers_c01_tbsp.json"), headers=GOOD
    )
    stack.client.get(f"/api/v1/jobs/{JOB_ID}/export?format=md")
    for key in ("source/original.mp4", "media/normalized.mp4", "frames/f-000000.jpg"):
        stack.s3.put_object(Bucket=BUCKET, Key=f"jobs/{JOB_ID}/{key}", Body=b"x")
    keep_id, keep_key = _created(stack)
    stack.upload(keep_key)
    assert _items(stack, JOB_ID) == 3 and _objects(stack, f"jobs/{JOB_ID}/") >= 5

    r = stack.client.delete(f"/api/v1/jobs/{JOB_ID}", headers=GOOD)
    assert r.status_code == 204 and r.content == b""
    assert _items(stack, JOB_ID) == 0
    assert _objects(stack, f"jobs/{JOB_ID}/") == 0
    assert cleaner.calls == [(JOB_ID, json.loads(_load_job())["attempts"])]
    assert _objects(stack, f"jobs/{keep_id}/") == 1 and stack.repo.get(keep_id) is not None

    again = stack.client.delete(f"/api/v1/jobs/{JOB_ID}", headers=GOOD)
    assert again.status_code == 404
    assert stack.client.get(f"/api/v1/jobs/{JOB_ID}").status_code == 404


def _load_job() -> str:
    from backend.tests.api.test_recipes_api import FIX

    return (FIX / "job_needs_review.json").read_text()


def test_delete_active_job_cancels_first(
    stack: Stack, cleaner: FakeCleaner, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id, key = _created(stack)
    stack.upload(key)
    stack.start(job_id)  # QUEUED (active)
    seen: list[JobStatus] = []
    real_delete = stack.repo.delete_job

    def record_then_delete(jid: str) -> None:
        job = stack.repo.get(jid)
        seen.append(job.status if job else JobStatus.CREATED)
        real_delete(jid)

    monkeypatch.setattr(stack.repo, "delete_job", record_then_delete)
    assert stack.client.delete(f"/api/v1/jobs/{job_id}", headers=GOOD).status_code == 204
    assert seen == [JobStatus.CANCELLED]


def test_delete_failure_keeps_job_for_retry(stack: Stack, cleaner: FakeCleaner) -> None:
    job_id, key = _created(stack)
    stack.upload(key)
    cleaner.fail = True
    r = stack.client.delete(f"/api/v1/jobs/{job_id}", headers=GOOD)
    assert r.status_code == 503 and r.json()["error"]["retryable"] is True
    assert stack.repo.get(job_id) is not None and _objects(stack, f"jobs/{job_id}/") == 1
    cleaner.fail = False
    assert stack.client.delete(f"/api/v1/jobs/{job_id}", headers=GOOD).status_code == 204


def test_export_and_delete_hide_other_owners(stack: Stack, cleaner: FakeCleaner) -> None:
    _seed(stack)
    other = _other_client(stack)
    assert other.get(f"/api/v1/jobs/{JOB_ID}/export").status_code == 404
    assert other.delete(f"/api/v1/jobs/{JOB_ID}", headers=GOOD).status_code == 404
    assert stack.repo.get(JOB_ID) is not None and cleaner.calls == []
