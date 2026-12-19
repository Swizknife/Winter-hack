"""POST /sessions, get_owner_hash and load_owned_job (handoff M2.3) against moto."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any

import boto3
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from moto import mock_aws

from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.auth.owner import (
    COOKIE_NAME,
    client_ip,
    get_owner_hash,
    hash_token,
    load_owned_job,
)
from backend.app.contracts.models import Job
from backend.app.core.settings import Settings
from backend.app.main import create_app
from backend.app.repositories.jobs import DynamoJobRepository
from backend.app.repositories.owners import DynamoOwnerRepository
from backend.tests.repositories.conftest import BUCKET, TABLE, create_table, make_job

pytestmark = pytest.mark.integration

ORIGIN = "http://localhost:5173"
GOOD = {"Origin": ORIGIN}


def _settings(**kw: Any) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        pipeline_mode="fixture",
        queue_mode="local",
        app_origin=ORIGIN,
        jobs_table=TABLE,
        recipe_bucket=BUCKET,
        **kw,
    )


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[FastAPI, DynamoJobRepository, Any]]:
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
        repo = DynamoJobRepository(settings, ddb=ddb, store=S3ObjectStore(settings, s3))
        app.state.job_repo = repo
        app.state.owner_repo = DynamoOwnerRepository(settings, ddb=ddb)

        @app.get("/api/v1/t/me")
        def me(owner: Annotated[str, Depends(get_owner_hash)]) -> dict[str, str]:
            return {"owner": owner}

        @app.get("/api/v1/t/jobs/{job_id}")
        def job(j: Annotated[Job, Depends(load_owned_job)]) -> dict[str, str]:
            return {"id": j.id}

        yield app, repo, ddb


def _client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_new_session_sets_hardened_cookie_and_stores_only_hash(stack) -> None:  # type: ignore[no-untyped-def]
    app, _, ddb = stack
    with _client(app) as c:
        r = c.post("/api/v1/sessions", headers=GOOD)
    assert r.status_code == 200 and r.json() == {"ownerCreated": True}
    header = r.headers["set-cookie"]
    for part in ("HttpOnly", "SameSite=strict", "Path=/api", "Max-Age=31536000"):
        assert part.lower() in header.lower()
    assert "secure" not in header.lower()
    token = r.cookies[COOKIE_NAME]
    assert len(token) == 43
    items = ddb.scan(TableName=TABLE)["Items"]  # test-only scan
    assert [i["PK"]["S"] for i in items] == [f"OWNER#{hash_token(token)}"]
    assert token not in str(items)


def test_secure_flag_when_configured(stack) -> None:  # type: ignore[no-untyped-def]
    app, _, _ = stack
    app.state.settings = _settings(cookie_secure=True)
    with _client(app) as c:
        r = c.post("/api/v1/sessions", headers=GOOD)
    assert "secure" in r.headers["set-cookie"].lower()


def test_existing_session_is_reused_not_rotated(stack) -> None:  # type: ignore[no-untyped-def]
    app, _, _ = stack
    with _client(app) as c:
        token = c.post("/api/v1/sessions", headers=GOOD).cookies[COOKIE_NAME]
        r = c.post("/api/v1/sessions", headers=GOOD)
        assert r.json() == {"ownerCreated": False}
        assert "set-cookie" not in r.headers
        assert c.get("/api/v1/t/me").json() == {"owner": hash_token(token)}


def test_unknown_or_malformed_cookie_gets_a_new_session(stack) -> None:  # type: ignore[no-untyped-def]
    app, _, _ = stack
    with _client(app) as c:
        c.cookies.set(COOKIE_NAME, "A" * 43, path="/api")  # well formed, never issued
        assert c.post("/api/v1/sessions", headers=GOOD).json() == {"ownerCreated": True}


def test_sessions_require_origin(stack) -> None:  # type: ignore[no-untyped-def]
    app, _, _ = stack
    with _client(app) as c:
        r = c.post("/api/v1/sessions")
    assert r.status_code == 403


def test_session_creation_rate_limited_per_ip(stack) -> None:  # type: ignore[no-untyped-def]
    app, _, _ = stack
    with _client(app) as c:

        def fresh(ip: str):  # type: ignore[no-untyped-def]
            c.cookies.clear()  # a cookie-less client: every call creates a new owner
            return c.post("/api/v1/sessions", headers={**GOOD, "X-Forwarded-For": ip})

        codes = [fresh("203.0.113.9") for _ in range(11)]
        other = fresh("203.0.113.10")
    assert [r.status_code for r in codes] == [200] * 10 + [429]
    last = codes[-1]
    assert last.json()["error"]["code"] == "rate_limited"
    assert int(last.headers["Retry-After"]) >= 1
    assert other.status_code == 200


@pytest.mark.parametrize("cookie", [None, "short", "A" * 43, "A" * 42 + "!"])
def test_missing_or_invalid_owner_is_401(stack, cookie: str | None) -> None:  # type: ignore[no-untyped-def]
    app, _, _ = stack
    with _client(app) as c:
        if cookie:
            c.cookies.set(COOKIE_NAME, cookie, path="/api")
        r = c.get("/api/v1/t/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_owned_job_loads_and_others_are_404(stack) -> None:  # type: ignore[no-untyped-def]
    app, repo, _ = stack
    with _client(app) as alice, _client(app) as bob:
        a = hash_token(alice.post("/api/v1/sessions", headers=GOOD).cookies[COOKIE_NAME])
        bob.post("/api/v1/sessions", headers=GOOD)
        job = make_job(7)
        repo.create(job, a)
        assert alice.get(f"/api/v1/t/jobs/{job.id}").json() == {"id": job.id}
        theirs = bob.get(f"/api/v1/t/jobs/{job.id}")
        missing = alice.get("/api/v1/t/jobs/job_" + "9" * 26)
        bad_id = alice.get("/api/v1/t/jobs/JOB_../../x")
    for r in (theirs, missing, bad_id):
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    assert theirs.json()["error"]["message"] == missing.json()["error"]["message"]


def test_client_ip_prefers_proxy_entry() -> None:
    class Req:
        def __init__(self, headers: dict[str, str]) -> None:
            self.headers = headers
            self.client = type("C", (), {"host": "10.0.0.2"})()

    assert client_ip(Req({"x-forwarded-for": "1.1.1.1, 203.0.113.5"})) == "203.0.113.5"  # type: ignore[arg-type]
    assert client_ip(Req({})) == "10.0.0.2"  # type: ignore[arg-type]
