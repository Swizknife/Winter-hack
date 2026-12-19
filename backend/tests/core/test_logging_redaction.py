import json
import logging

import pytest

from backend.app.core.logging import REDACTED, JobLogger, JsonFormatter, redact


def _capture(caplog: pytest.LogCaptureFixture) -> dict:  # type: ignore[type-arg]
    return json.loads(JsonFormatter().format(caplog.records[-1]))


def test_presigned_url_signature_removed() -> None:
    url = "https://b.s3.amazonaws.com/jobs/x?X-Amz-Credential=ABC&X-Amz-Signature=deadbeef"
    out = redact(f"upload to {url}")
    assert "deadbeef" not in out and "ABC" not in out and REDACTED in out


def test_legacy_signed_url_removed() -> None:
    out = redact("https://b.s3.amazonaws.com/k?AWSAccessKeyId=X&Signature=abc%3D&Expires=1")
    assert "abc" not in out and "AWSAccessKeyId" not in out


def test_sensitive_fields_dropped(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    JobLogger("job_01", stage="speech").info(
        "done",
        transcript="namak daal do",
        text_original="thoda sa",
        upload_url="https://x",
        cookie="owner_token=abc",
        frames=8,
    )
    rec = _capture(caplog)
    assert rec["job_id"] == "job_01" and rec["stage"] == "speech" and rec["frames"] == 8
    for key in ("transcript", "text_original", "upload_url", "cookie"):
        assert rec[key] == REDACTED
    assert "namak" not in json.dumps(rec)


def test_keys_and_bearer_in_message(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    fake_key = "AKIA" + "X" * 16  # built at runtime so secret scanners don't flag the test
    logging.getLogger("t").info(f"key {fake_key} auth Bearer abc.def")
    rec = _capture(caplog)
    assert fake_key not in rec["msg"] and "abc.def" not in rec["msg"]
