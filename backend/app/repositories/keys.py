"""DynamoDB key helpers and the opaque list cursor (docs/DATABASE.md §3). Owner: M2."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

from backend.app.contracts.errors import ApiError, ErrorCode

META = "META"
RECIPE_PREFIX = "RECIPE#"
GSI1 = "GSI1"


def job_pk(job_id: str) -> str:
    return f"JOB#{job_id}"


def owner_pk(owner_hash: str) -> str:
    return f"OWNER#{owner_hash}"


def created_sk(created_at: str) -> str:
    return f"CREATED#{created_at}"


def recipe_sk(version: int) -> str:
    if version < 1 or version > 99_999:
        raise ValueError("recipe version must be 1..99999")
    return f"{RECIPE_PREFIX}v{version:05d}"


def recipe_body_key(job_id: str, version: int) -> str:
    return f"jobs/{job_id}/artifacts/recipe_v{version}.json"


_CURSOR_KEYS = frozenset({"PK", "SK", "GSI1PK", "GSI1SK"})


def encode_cursor(last_evaluated_key: dict[str, Any]) -> str:
    """LastEvaluatedKey (low-level wire format) -> opaque base64url JSON of its string values."""
    plain = {k: v["S"] for k, v in last_evaluated_key.items()}
    raw = json.dumps(plain, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, owner_hash: str) -> dict[str, Any]:
    """Opaque cursor -> ExclusiveStartKey. Rejects tampered cursors and other owners' cursors."""
    bad = ApiError(ErrorCode.INVALID_REQUEST, "The list cursor is not valid.")
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        plain = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise bad from None
    if (
        not isinstance(plain, dict)
        or set(plain) != _CURSOR_KEYS
        or not all(isinstance(v, str) for v in plain.values())
        or plain["GSI1PK"] != owner_pk(owner_hash)
    ):
        raise bad
    return {k: {"S": v} for k, v in plain.items()}
