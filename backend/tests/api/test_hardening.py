"""Hardening (handoff M2.9): ownership on every route, junk bodies, rate limits, latency, OpenAPI.

SECURITY.md rows covered here: 3 (authorization on every route), 9/10 (input validation, no
stack traces), 11 (rate limits).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from backend.app.services.rate_limit import TokenBucket
from backend.scripts.export_openapi import openapi_document
from backend.tests.api.test_jobs_api import GOOD, Stack, _created, _other_client, stack
from backend.tests.api.test_recipes_api import JOB_ID, _load, _seed

__all__ = ["stack"]
pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]


def _job_routes(stack: Stack) -> list[tuple[str, str]]:
    """Every /jobs/{job_id}* operation the app serves (from its own OpenAPI document; FastAPI
    nests included routers, so app.routes is not flat)."""
    paths = stack.app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, ops in paths.items()
        if "{job_id}" in path
        for method in ops
    )


def test_every_job_route_is_owner_checked(stack: Stack) -> None:
    """Discovered from the app, so a new route can never skip the check."""
    _seed(stack)
    routes = _job_routes(stack)
    assert len(routes) == 10  # update when adding a /jobs/{id} route (and keep this test)
    other = _other_client(stack)
    body = _load("answers_c01_tbsp.json")
    for method, path in routes:
        url = path.replace("{job_id}", JOB_ID)
        r = other.request(method, url, headers=GOOD, json=body if method == "PATCH" else None)
        assert r.status_code == 404, (method, path, r.status_code)
        assert r.json()["error"]["code"] == "not_found"
    assert stack.repo.get(JOB_ID) is not None  # nothing was changed by the other owner


def test_every_job_route_needs_a_session(stack: Stack) -> None:
    from fastapi.testclient import TestClient

    anon = TestClient(stack.app, raise_server_exceptions=False)
    for method, path in _job_routes(stack):
        r = anon.request(method, path.replace("{job_id}", JOB_ID), headers=GOOD)
        assert r.status_code == 401, (method, path)


JUNK: list[Any] = [
    None,
    "",
    "not json",
    [],
    [1, 2, 3],
    {"__proto__": {"x": 1}},
    {"consent": "true", "sizeBytes": -1},
    {"expectedVersion": "1"},
    {"expectedVersion": 1, "answers": [{"clarificationId": None, "choice": "nope"}]},
    {"expectedVersion": 1, "edits": [{"op": "drop_table", "targetId": "x", "value": {}}]},
    {"expectedVersion": 1, "edits": [{"op": "update_step", "targetId": "s-01", "value": []}]},
    {"a" * 5000: "b" * 5000},
    {"nested": [[[[[[[[[[{}]]]]]]]]]]},
    {"filename": "\u0000\ud800", "contentType": "video/mp4"},
]


@pytest.mark.parametrize("payload", JUNK, ids=range(len(JUNK)))
def test_junk_bodies_never_500(stack: Stack, payload: Any) -> None:
    _seed(stack)
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    headers = {**GOOD, "Content-Type": "application/json"}
    for method, url in (
        ("POST", "/api/v1/jobs"),
        ("PATCH", f"/api/v1/jobs/{JOB_ID}/answers"),
    ):
        r = stack.client.request(method, url, content=raw.encode(), headers=headers)
        assert r.status_code in {400, 422}, (method, payload, r.status_code)
        err = r.json()["error"]
        assert err["code"] == "invalid_request" and "Traceback" not in json.dumps(err)
    assert stack.repo.get_recipe(JOB_ID).version == 1  # type: ignore[union-attr]


def test_per_owner_request_limit(stack: Stack) -> None:
    stack.app.state.owner_limiter = TokenBucket(5, 60.0)
    codes = [stack.client.get("/api/v1/jobs").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    r = stack.client.get("/api/v1/jobs")
    assert r.json()["error"]["details"]["reason"] == "requests_per_minute"
    assert int(r.headers["Retry-After"]) >= 1
    assert _other_client(stack).get("/api/v1/jobs").status_code == 200  # per owner


def test_get_job_p95_under_100ms(stack: Stack) -> None:
    job_id, _ = _created(stack)
    stack.client.get(f"/api/v1/jobs/{job_id}")  # warm up
    samples = []
    for _ in range(60):
        t0 = time.perf_counter()
        assert stack.client.get(f"/api/v1/jobs/{job_id}").status_code == 200
        samples.append(time.perf_counter() - t0)
    p95 = sorted(samples)[int(len(samples) * 0.95) - 1]
    assert p95 < 0.100, f"p95 {p95 * 1000:.1f} ms"


def test_openapi_is_committed_and_current() -> None:
    committed = (ROOT / "contracts" / "openapi.json").read_text()
    assert openapi_document() == committed, (
        "run: uv run python -m backend.scripts.export_openapi > contracts/openapi.json"
    )
    doc = json.loads(committed)
    for path, methods in doc["paths"].items():
        for method, op in methods.items():
            if path.startswith("/api/"):
                assert any(code.startswith("4") for code in op["responses"]), (method, path)
