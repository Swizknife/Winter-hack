"""Jobs API (handoff M2.5) against moto S3 + DynamoDB, a recording queue and a fake prober."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from backend.app.adapters.aws.clients import client
from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.auth.owner import COOKIE_NAME
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.state_machine import InvalidStateTransition
from backend.app.core.settings import Settings
from backend.app.main import create_app
from backend.app.repositories.jobs import DynamoJobRepository
from backend.app.repositories.owners import DynamoOwnerRepository
from backend.app.services.media_validation import ProbeResult
from backend.tests.repositories.conftest import BUCKET, TABLE, create_table

pytestmark = pytest.mark.integration

ORIGIN = "http://localhost:5173"
GOOD = {"Origin": ORIGIN}
OK_PROBE = ProbeResult(duration_s=95.4321, video_codec="h264", audio_codec="aac")


@dataclass
class RecordingQueue:
    sent: list[tuple[str, int]] = field(default_factory=list)
    fail: bool = False

    def enqueue(self, job_id: str, attempt: int) -> None:
        if self.fail:
            raise RuntimeError("sqs down")
        self.sent.append((job_id, attempt))


@dataclass
class Stack:
    client: TestClient
    s3: Any
    repo: DynamoJobRepository
    queue: RecordingQueue
    probe: dict[str, Any]
    app: Any

    def body(self, **kw: Any) -> dict[str, Any]:
        return {
            "consent": True,
            "consentVersion": "2026-12-v1",
            "filename": "../../Dadi's halwa<script>.mp4",
            "contentType": "video/mp4",
            "sizeBytes": 5_000,
            "languageHint": "hi-en",
            **kw,
        }

    def create(self, **kw: Any) -> Any:
        return self.client.post("/api/v1/jobs", json=self.body(**kw), headers=GOOD)

    def upload(self, key: str, size: int = 5_000) -> None:
        self.s3.put_object(Bucket=BUCKET, Key=key, Body=b"\0" * size)

    def start(self, job_id: str) -> Any:
        return self.client.post(f"/api/v1/jobs/{job_id}/start", headers=GOOD)


def _settings(**kw: Any) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        pipeline_mode="fixture",
        queue_mode="local",
        app_origin=ORIGIN,
        jobs_table=TABLE,
        recipe_bucket=BUCKET,
        max_upload_mb=1,
        **kw,
    )


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> Iterator[Stack]:
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        ddb = boto3.client("dynamodb", region_name="us-east-1")
        s3 = boto3.client("s3", region_name="us-east-1")
        create_table(ddb)
        s3.create_bucket(Bucket=BUCKET)
        settings = _settings()
        app = create_app(settings)
        store = S3ObjectStore(settings, client("s3", settings))  # M4 factory: SigV4
        repo = DynamoJobRepository(settings, ddb=ddb, store=store)
        queue = RecordingQueue()
        probe: dict[str, Any] = {"result": OK_PROBE}

        def prober(url: str) -> ProbeResult:
            assert url.startswith("https://") and "X-Amz-Signature" in url
            if isinstance(probe["result"], Exception):
                raise probe["result"]
            result: ProbeResult = probe["result"]
            return result

        app.state.job_repo = repo
        app.state.owner_repo = DynamoOwnerRepository(settings, ddb=ddb)
        app.state.object_store = store
        app.state.job_queue = queue
        app.state.prober = prober
        with TestClient(app, raise_server_exceptions=False) as c:
            c.post("/api/v1/sessions", headers=GOOD)
            yield Stack(c, s3, repo, queue, probe, app)


def _other_client(stack: Stack) -> TestClient:
    other = TestClient(stack.app, raise_server_exceptions=False)
    other.post("/api/v1/sessions", headers=GOOD)
    return other


# ---------------------------------------------------------------- POST /jobs
def test_create_returns_presigned_put_and_created_job(stack: Stack) -> None:
    r = stack.create()
    assert r.status_code == 201
    data = r.json()
    job = data["job"]
    assert job["id"].startswith("job_") and len(job["id"]) == 30
    assert job["status"] == "CREATED" and job["attempts"] == 0
    assert set(job["stageProgress"]) >= {"normalize", "transcribe", "validate"}
    assert all(s["state"] == "pending" for s in job["stageProgress"].values())
    assert job["media"]["filename"] == "Dadi_s halwa_script_.mp4"
    assert data["objectKey"] == f"jobs/{job['id']}/source/original.mp4"
    assert data["uploadHeaders"] == {"Content-Type": "video/mp4"}
    assert "X-Amz-Signature" in data["uploadUrl"]
    assert "ownerHash" not in job


def test_create_mov_key(stack: Stack) -> None:
    data = stack.create(contentType="video/quicktime").json()
    assert data["objectKey"].endswith("/source/original.mov")


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"consent": False}, 400, "invalid_request"),
        ({"sizeBytes": 2 * 1024 * 1024}, 413, "media_too_large"),
        ({"contentType": "video/x-msvideo"}, 400, "invalid_request"),  # contract Literal
        ({"sizeBytes": "5000"}, 400, "invalid_request"),
        ({"filename": "x" * 201}, 400, "invalid_request"),
    ],
)
def test_create_rejects(stack: Stack, overrides: dict[str, Any], status: int, code: str) -> None:
    r = stack.create(**overrides)
    assert r.status_code == status
    assert r.json()["error"]["code"] == code


def test_create_requires_session_and_origin(stack: Stack) -> None:
    anon = TestClient(stack.app, raise_server_exceptions=False)
    assert anon.post("/api/v1/jobs", json=stack.body(), headers=GOOD).status_code == 401
    assert stack.client.post("/api/v1/jobs", json=stack.body()).status_code == 403


def test_active_job_cap(stack: Stack) -> None:
    for _ in range(2):  # MAX_ACTIVE_JOBS_PER_OWNER default 2
        job_id = stack.create().json()["job"]["id"]
        stack.upload(f"jobs/{job_id}/source/original.mp4")
        assert stack.start(job_id).status_code == 202
    r = stack.create()
    assert r.status_code == 429
    assert r.json()["error"]["details"]["reason"] == "active_jobs"
    assert r.headers["Retry-After"] == "30"


def test_hourly_job_limit(stack: Stack) -> None:
    codes = [stack.create().status_code for _ in range(11)]  # default 10/hour, CREATED not active
    assert codes == [201] * 10 + [429]
    r = stack.create()
    assert r.json()["error"]["details"]["reason"] == "jobs_per_hour"
    assert 1 <= int(r.headers["Retry-After"]) <= 3600


# ---------------------------------------------------------------- POST /start
def _created(stack: Stack) -> tuple[str, str]:
    data = stack.create().json()
    return data["job"]["id"], data["objectKey"]


def test_start_happy_path_enqueues_once(stack: Stack) -> None:
    job_id, key = _created(stack)
    stack.upload(key)
    r = stack.start(job_id)
    assert r.status_code == 202
    job = r.json()
    assert job["status"] == "QUEUED" and job["attempts"] == 1
    assert job["media"]["durationS"] == 95.432
    assert (job["media"]["videoCodec"], job["media"]["audioCodec"]) == ("h264", "aac")
    assert stack.queue.sent == [(job_id, 1)]

    again = stack.start(job_id)  # idempotent: 200, current job, no second message
    assert again.status_code == 200 and again.json()["status"] == "QUEUED"
    assert stack.queue.sent == [(job_id, 1)]


def test_start_missing_upload(stack: Stack) -> None:
    job_id, _ = _created(stack)
    r = stack.start(job_id)
    assert r.status_code == 409
    assert r.json()["error"] == {**r.json()["error"], "code": "upload_missing", "retryable": True}
    assert stack.queue.sent == []


def test_start_expired_upload(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    job_id, _ = _created(stack)
    from backend.app.services.jobs import JobService

    monkeypatch.setattr(JobService, "_age_s", staticmethod(lambda job: 601.0))
    r = stack.start(job_id)
    assert r.status_code == 410 and r.json()["error"]["code"] == "upload_expired"


def test_start_lying_size_is_rejected_and_deleted(stack: Stack) -> None:
    job_id, key = _created(stack)
    stack.upload(key, size=1024 * 1024 + 1)  # declared 5000, actually > 1 MB
    r = stack.start(job_id)
    assert r.status_code == 413 and r.json()["error"]["code"] == "media_too_large"
    assert stack.s3.list_objects_v2(Bucket=BUCKET, Prefix=f"jobs/{job_id}/")["KeyCount"] == 0
    assert stack.repo.get(job_id).status.value == "CREATED"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("probe", "status", "code"),
    [
        (ApiError(ErrorCode.INVALID_MEDIA, "x"), 422, "invalid_media"),
        (ProbeResult(95.0, "av1", "aac"), 422, "unsupported_codec"),
        (ProbeResult(95.0, "h264", "flac"), 422, "unsupported_codec"),
        (ProbeResult(10.0, "h264", "aac"), 422, "media_too_short"),
        (ProbeResult(301.0, "h264", "aac"), 422, "media_too_long"),
        (ProbeResult(None, "h264", "aac"), 422, "invalid_media"),
    ],
)
def test_start_media_checks(stack: Stack, probe: Any, status: int, code: str) -> None:
    job_id, key = _created(stack)
    stack.upload(key)
    stack.probe["result"] = probe
    r = stack.start(job_id)
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert stack.queue.sent == []


def test_start_without_audio_is_allowed(stack: Stack) -> None:
    job_id, key = _created(stack)
    stack.upload(key)
    stack.probe["result"] = ProbeResult(60.0, "hevc", None)
    r = stack.start(job_id)
    assert r.status_code == 202 and r.json()["media"]["audioCodec"] is None


def test_enqueue_failure_reverts_then_retry_succeeds(stack: Stack) -> None:
    job_id, key = _created(stack)
    stack.upload(key)
    stack.queue.fail = True
    r = stack.start(job_id)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "internal_error" and r.json()["error"]["retryable"]
    assert stack.repo.get(job_id).status.value == "UPLOADED"  # type: ignore[union-attr]
    stack.queue.fail = False
    r = stack.start(job_id)
    assert r.status_code == 202 and r.json()["status"] == "QUEUED"
    assert stack.queue.sent == [(job_id, 1)]


def test_losing_a_concurrent_start_sends_nothing(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another request moved the job CREATED -> UPLOADED -> QUEUED first: this one must not
    enqueue. (moto is not atomic across threads, so the race is simulated deterministically.)"""
    job_id, key = _created(stack)
    stack.upload(key)
    real_mark = stack.repo.mark_uploaded

    def winner_first(jid: str, media: Any) -> Any:
        real_mark(jid, media)
        stack.repo.transition(jid, *_statuses("UPLOADED", "QUEUED"))
        stack.queue.sent.append((jid, 1))  # the winner's single message
        raise InvalidStateTransition(*_statuses("QUEUED", "UPLOADED"))

    monkeypatch.setattr(stack.repo, "mark_uploaded", winner_first)
    r = stack.start(job_id)
    assert r.status_code == 200 and r.json()["status"] == "QUEUED"
    assert stack.queue.sent == [(job_id, 1)]


def _statuses(a: str, b: str) -> tuple[Any, Any]:
    from backend.app.contracts.enums import JobStatus

    return JobStatus(a), JobStatus(b)


# ---------------------------------------------------------------- GET /jobs, /jobs/{id}
def test_list_and_pagination(stack: Stack) -> None:
    ids = [stack.create().json()["job"]["id"] for _ in range(3)]
    page = stack.client.get("/api/v1/jobs?limit=2").json()
    assert [j["id"] for j in page["items"]] == ids[::-1][:2]
    rest = stack.client.get("/api/v1/jobs", params={"cursor": page["nextCursor"]}).json()
    assert [j["id"] for j in rest["items"]] == [ids[0]]
    for bad in ("limit=0", "limit=51", "cursor=garbage"):
        r = stack.client.get(f"/api/v1/jobs?{bad}")
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"
    other = _other_client(stack)
    assert other.get("/api/v1/jobs").json() == {"items": [], "nextCursor": None}


def test_get_job_no_store_and_ownership(stack: Stack) -> None:
    job_id, _ = _created(stack)
    r = stack.client.get(f"/api/v1/jobs/{job_id}")
    assert r.status_code == 200 and r.json()["id"] == job_id
    assert r.headers["Cache-Control"] == "no-store"
    other = _other_client(stack)
    for path in (f"/api/v1/jobs/{job_id}", f"/api/v1/jobs/{job_id}/start"):
        call = other.get if path.endswith(job_id) else other.post
        resp = call(path, headers=GOOD)
        assert resp.status_code == 404 and resp.json()["error"]["code"] == "not_found"
    assert COOKIE_NAME in stack.client.cookies
