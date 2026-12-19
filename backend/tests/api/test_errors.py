from fastapi.testclient import TestClient

from backend.tests.api.conftest import GOOD


def err(resp):  # type: ignore[no-untyped-def]
    return resp.json()["error"]


def test_unknown_exception_is_500_envelope_without_internals(client: TestClient) -> None:
    r = client.get("/t/boom")
    assert r.status_code == 500
    e = err(r)
    assert e["code"] == "internal_error" and e["retryable"] is False and e["details"] == {}
    assert "secret-xyz" not in r.text and "Traceback" not in r.text and "RuntimeError" not in r.text
    assert e["requestId"] == r.headers["x-request-id"]


def test_api_error_uses_contract_status_code_and_details(client: TestClient) -> None:
    r = client.get("/t/api-error")
    assert r.status_code == 409
    assert err(r) | {"requestId": "x"} == {
        "code": "version_conflict",
        "message": "stale",
        "retryable": False,
        "details": {"currentVersion": 4},
        "requestId": "x",
    }


def test_rate_limited_sets_retry_after(client: TestClient) -> None:
    r = client.get("/t/rate")
    assert r.status_code == 429 and r.headers["retry-after"] == "7"
    assert err(r)["retryable"] is True


def test_validation_error_is_400_and_never_echoes_input(client: TestClient) -> None:
    r = client.post("/t/validate", json={"n": "hunter2-private"}, headers=GOOD)
    assert r.status_code == 400
    e = err(r)
    assert e["code"] == "invalid_request"
    assert e["details"]["fields"][0]["loc"] == ["body", "n"]
    assert "hunter2-private" not in r.text


def test_malformed_json_is_400_envelope(client: TestClient) -> None:
    r = client.post(
        "/t/validate", content=b"{not json", headers={**GOOD, "Content-Type": "application/json"}
    )
    assert r.status_code == 400 and err(r)["code"] == "invalid_request"


def test_unknown_route_and_wrong_method_use_the_envelope(client: TestClient) -> None:
    r = client.get("/no/such/route")
    assert r.status_code == 404 and err(r)["code"] == "not_found"
    r = client.delete("/t/api-error", headers=GOOD)
    assert r.status_code == 405 and err(r)["code"] == "invalid_request"


def test_aws_throttling_is_503_retryable(client: TestClient) -> None:
    r = client.get("/t/throttle")
    assert r.status_code == 503
    assert err(r)["code"] == "internal_error" and err(r)["retryable"] is True
    assert "arn:aws" not in r.text


def test_other_aws_errors_do_not_leak_resource_names(client: TestClient) -> None:
    r = client.get("/t/denied")
    assert r.status_code == 500 and err(r)["retryable"] is False
    assert "arn:aws" not in r.text and "secret-table" not in r.text


def test_botocore_connectivity_error_is_503_retryable(client: TestClient) -> None:
    r = client.get("/t/botocore")
    assert r.status_code == 503 and err(r)["retryable"] is True
    assert "internal.example" not in r.text
