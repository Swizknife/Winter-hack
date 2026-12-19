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
