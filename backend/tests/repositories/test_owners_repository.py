from __future__ import annotations

from typing import Any

import pytest

from backend.app.core.settings import Settings
from backend.app.repositories.owners import DynamoOwnerRepository

from .conftest import OTHER, OWNER

pytestmark = pytest.mark.integration


def test_create_is_conditional_and_exists(aws: tuple[Any, Any], settings: Settings) -> None:
    owners = DynamoOwnerRepository(settings, ddb=aws[0])
    assert owners.exists(OWNER) is False
    assert owners.create(OWNER) is True
    assert owners.create(OWNER) is False
    assert owners.exists(OWNER) is True
    assert owners.exists(OTHER) is False


def test_take_job_slot_hourly_window(aws: tuple[Any, Any], settings: Settings) -> None:
    owners = DynamoOwnerRepository(settings, ddb=aws[0])
    owners.create(OWNER)
    t = 7200.0 + 100  # 100 s into an hour window
    assert [owners.take_job_slot(OWNER, 3, now=t) for _ in range(3)] == [0, 0, 0]
    assert owners.take_job_slot(OWNER, 3, now=t) == 3500  # seconds until the window resets
    assert owners.take_job_slot(OWNER, 3, now=t + 3500) == 0  # new window
    assert owners.take_job_slot(OTHER, 3, now=t) > 0  # unknown owner: never creates an item
    assert owners.exists(OTHER) is False
