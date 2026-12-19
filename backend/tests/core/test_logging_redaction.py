import json
import logging

import pytest

from backend.app.core.logging import REDACTED, JobLogger, JsonFormatter, redact, redact_value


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


@pytest.mark.parametrize(
    "key", ["input_tokens", "output_tokens", "total_tokens", "max_tokens", "token_count", "tokens"]
)
def test_token_counts_are_kept(key: str) -> None:
    assert redact_value(key, 1234) == 1234


@pytest.mark.parametrize(
    "key", ["token", "access_token", "session_token", "owner_token", "refresh_token", "id_token"]
)
def test_credential_tokens_still_redacted(key: str) -> None:
    assert redact_value(key, "abc123") == REDACTED
    assert redact_value(key, 99) == REDACTED


def test_token_count_name_with_string_value_is_redacted() -> None:
    assert redact_value("output_tokens", "sk-secret") == REDACTED
