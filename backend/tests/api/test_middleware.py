import logging

import pytest
from fastapi.testclient import TestClient

from backend.app.api.middleware import MAX_BODY_BYTES
from backend.tests.api.conftest import GOOD


def test_request_id_is_generated_as_a_ulid(client: TestClient) -> None:
    rid = client.get("/healthz").headers["x-request-id"]
    assert len(rid) == 26 and rid.isalnum()


def test_valid_caller_request_id_is_echoed_into_header_and_error(client: TestClient) -> None:
    r = client.get("/t/api-error", headers={"X-Request-Id": "trace_abc-123"})
    assert r.headers["x-request-id"] == "trace_abc-123"
    assert r.json()["error"]["requestId"] == "trace_abc-123"


@pytest.mark.parametrize("bad", ["has space", "x" * 65, "semi;colon", "caf\u00e9"])
def test_unsafe_request_id_is_replaced(client: TestClient, bad: str) -> None:
    rid = client.get("/healthz", headers={"X-Request-Id": bad.encode("latin-1")}).headers[
        "x-request-id"
    ]
    assert rid != bad and len(rid) == 26


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://evil.example"},
        {"Origin": "http://localhost:5173.evil.example"},
        {"Origin": "https://localhost:5173"},
        {"Origin": "null"},
        {},
    ],
)
def test_post_with_bad_or_missing_origin_is_403(
    client: TestClient, headers: dict[str, str]
) -> None:
    r = client.post("/t/validate", json={"n": 1}, headers=headers)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "invalid_request"
    assert r.json()["error"]["requestId"] == r.headers["x-request-id"]


def test_post_with_matching_origin_passes(client: TestClient) -> None:
    assert client.post("/t/validate", json={"n": 1}, headers=GOOD).json() == {"n": 1}


@pytest.mark.parametrize("method", ["DELETE", "PATCH", "PUT"])
def test_every_non_get_method_is_origin_checked(client: TestClient, method: str) -> None:
    assert (
        client.request(method, "/t/validate", headers={"Origin": "http://evil.example"}).status_code
        == 403
    )


def test_get_needs_no_origin(client: TestClient) -> None:
    assert client.get("/healthz").status_code == 200


def test_body_at_the_limit_is_accepted_and_one_byte_over_is_400(client: TestClient) -> None:
    ok = client.post("/t/body", content=b"a" * MAX_BODY_BYTES, headers=GOOD)
    assert ok.status_code == 200 and ok.json() == {"size": MAX_BODY_BYTES}
    over = client.post("/t/body", content=b"a" * (MAX_BODY_BYTES + 1), headers=GOOD)
    assert over.status_code == 400
    assert over.json()["error"]["code"] == "invalid_request"
    assert over.json()["error"]["details"] == {"maxBytes": MAX_BODY_BYTES}
    assert over.json()["error"]["requestId"] == over.headers["x-request-id"]


def test_chunked_body_over_the_limit_is_400_without_content_length(client: TestClient) -> None:
    def chunks():  # type: ignore[no-untyped-def]
        for _ in range(5):
            yield b"a" * (MAX_BODY_BYTES // 4)

    r = client.post("/t/body", content=chunks(), headers=GOOD)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"


def test_access_log_has_route_template_and_no_raw_path_or_cookie(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="andaaz.access")
    client.get("/t/items/job_01SECRETID", headers={"Cookie": "andaaz_owner=tok123"})
    [rec] = [r for r in caplog.records if r.name == "andaaz.access"]
    assert rec.route == "/t/items/{item_id}"  # type: ignore[attr-defined]
    assert rec.method == "GET" and rec.status == 200  # type: ignore[attr-defined]
    assert rec.latency_ms >= 0  # type: ignore[attr-defined]
    assert "job_01SECRETID" not in repr(rec.__dict__) and "tok123" not in repr(rec.__dict__)


def test_unmatched_route_is_logged_as_unmatched(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="andaaz.access")
    client.get("/no/such/job_01SECRETID")
    [rec] = [r for r in caplog.records if r.name == "andaaz.access"]
    assert rec.route == "unmatched" and rec.status == 404  # type: ignore[attr-defined]


def test_chunked_body_boundary_is_exact(client: TestClient) -> None:
    def chunks(total: int):  # type: ignore[no-untyped-def]
        yield b"a" * (total // 2)
        yield b"a" * (total - total // 2)

    ok = client.post("/t/body", content=chunks(MAX_BODY_BYTES), headers=GOOD)
    assert ok.status_code == 200 and ok.json() == {"size": MAX_BODY_BYTES}
    over = client.post("/t/body", content=chunks(MAX_BODY_BYTES + 1), headers=GOOD)
    assert over.status_code == 400


def test_oversized_chunked_json_on_a_typed_route_keeps_the_specific_error(
    client: TestClient,
) -> None:
    def chunks():  # type: ignore[no-untyped-def]
        yield b'{"n": 1, "pad": "'
        for _ in range(5):
            yield b"a" * (MAX_BODY_BYTES // 4)
        yield b'"}'

    r = client.post(
        "/t/validate", content=chunks(), headers={**GOOD, "Content-Type": "application/json"}
    )
    assert r.status_code == 400
    e = r.json()["error"]
    assert e["message"] == "The request body is too large."
    assert e["details"] == {"maxBytes": MAX_BODY_BYTES}
