"""DynamoDB readiness probe for /readyz. Lives here because only repositories/ may talk to
DynamoDB (SECURITY.md row 17). Owner: M2."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from backend.app.adapters.aws.clients import client
from backend.app.core.settings import Settings


def table_check(settings: Settings) -> Callable[[], Any]:
    """Build the client now (on the caller's thread); return the blocking DescribeTable call."""
    ddb = client("dynamodb", settings)
    return lambda: ddb.describe_table(TableName=settings.table_name)
