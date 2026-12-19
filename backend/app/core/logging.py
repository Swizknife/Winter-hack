"""Shared JSON logger with redaction (SECURITY.md #25). Owner: M4.

Usage:
    from backend.app.core.logging import configure_logging, get_logger, JobLogger
    configure_logging("INFO")
    log = get_logger(__name__)
    log.info("job claimed", extra={"job_id": job_id, "stage": "normalize"})

    jlog = JobLogger(job_id, stage="vision")
    jlog.info("window done", frames=8, latency_ms=812)

Never pass transcripts, recipe text, model output, cookies or URLs. The filter below
redacts them anyway as a safety net.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

REDACTED = "[REDACTED]"

# Field names whose values are always dropped.
_SENSITIVE_KEY = re.compile(
    r"^(text.*|transcript.*|translation.*|.*token.*|.*secret.*|.*password.*|cookie|"
    r"set-cookie|authorization|.*url|upload_?url|presigned.*|image.*bytes|prompt.*|"
    r"model_?output.*|recipe_?text.*|instruction.*)$",
    re.IGNORECASE,
)
# Token *counts* (input_tokens, output_tokens, max_tokens, token_count) are metrics, not secrets.
# Only numbers pass; a string under such a name is still redacted.
_TOKEN_COUNT_KEY = re.compile(r"^(.*_)?tokens(_.*)?$|^(.*_)?token_count$", re.IGNORECASE)
# Patterns removed from any string value / message.
_PATTERNS = [
    # Any URL query string carrying a signature (SigV4 or legacy) loses the whole query.
    (
        re.compile(
            r"(https?://[^\s\"'?]+)\?[^\s\"']*(Signature|Credential|AWSAccessKeyId)[^\s\"']*",
            re.IGNORECASE,
        ),
        r"\1?" + REDACTED,
    ),
    (
        re.compile(r"X-Amz-(Signature|Credential|Security-Token)=[^&\s\"']+", re.IGNORECASE),
        r"X-Amz-\1=" + REDACTED,
    ),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), REDACTED),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]+"), r"\1 " + REDACTED),
    (re.compile(r"(?i)(owner_token|session|cookie)=([^;\s]+)"), r"\1=" + REDACTED),
]

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def redact_value(key: str, value: Any) -> Any:
    if (
        _TOKEN_COUNT_KEY.match(key)
        and isinstance(value, int | float)
        and not isinstance(value, bool)
    ):
        return value
    if _SENSITIVE_KEY.match(key):
        return REDACTED
    return redact(value)


def redact(value: Any) -> Any:
    """Recursively redact a log value."""
    if isinstance(value, str):
        for pattern, repl in _PATTERNS:
            value = pattern.sub(repl, value)
        return value
    if isinstance(value, dict):
        return {k: redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                payload[key] = redact_value(key, value)
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            payload["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON handler on the root logger (call once at process start)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("botocore", "boto3", "urllib3", "s3transfer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


class JobLogger:
    """Logger bound to one job (and optionally a stage). Fields are metrics only."""

    def __init__(self, job_id: str, stage: str | None = None, *, name: str = "andaaz.job") -> None:
        self._log = logging.getLogger(name)
        self.job_id = job_id
        self.stage = stage

    def bind(self, stage: str) -> JobLogger:
        return JobLogger(self.job_id, stage, name=self._log.name)

    def _emit(self, level: int, msg: str, fields: dict[str, Any], exc: bool = False) -> None:
        extra = {"job_id": self.job_id, **({"stage": self.stage} if self.stage else {}), **fields}
        self._log.log(level, msg, extra=extra, exc_info=exc)

    def debug(self, msg: str, **fields: Any) -> None:
        self._emit(logging.DEBUG, msg, fields)

    def info(self, msg: str, **fields: Any) -> None:
        self._emit(logging.INFO, msg, fields)

    def warning(self, msg: str, **fields: Any) -> None:
        self._emit(logging.WARNING, msg, fields)

    def error(self, msg: str, **fields: Any) -> None:
        self._emit(logging.ERROR, msg, fields)

    def exception(self, msg: str, **fields: Any) -> None:
        self._emit(logging.ERROR, msg, fields, exc=True)
