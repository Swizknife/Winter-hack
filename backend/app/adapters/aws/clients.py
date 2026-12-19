"""boto3 client factory: one place for region, profile, timeouts and retries. Owner: M4."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config

from backend.app.core.settings import Settings

_SLOW_SERVICES = {"bedrock-runtime"}


@lru_cache(maxsize=4)
def _session(region: str, profile: str | None) -> boto3.session.Session:
    return boto3.session.Session(region_name=region, profile_name=profile)


def client(service: str, settings: Settings) -> Any:
    """Return a boto3 client with connect 5 s, bounded read timeout, adaptive retries (max 3)."""
    read_timeout = settings.model_timeout_s if service in _SLOW_SERVICES else 30
    config = Config(
        connect_timeout=5,
        read_timeout=read_timeout,
        retries={"mode": "adaptive", "max_attempts": 3},
        signature_version="s3v4" if service == "s3" else None,
    )
    session = _session(settings.aws_region, settings.aws_profile)
    return session.client(service, config=config)  # type: ignore[call-overload]
