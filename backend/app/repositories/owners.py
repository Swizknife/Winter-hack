"""Owner items (DATABASE.md §3.3, A14). Owner: M2.

Only the SHA-256 hex of the owner token is ever stored. The per-hour job counter (A15) is added
with the jobs API (M2.5).
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from backend.app.adapters.aws.clients import client
from backend.app.core.settings import Settings

from . import keys
from .jobs import now_iso


class DynamoOwnerRepository:
    def __init__(self, settings: Settings, ddb: Any | None = None) -> None:
        self._table = settings.table_name
        self._ddb = ddb or client("dynamodb", settings)

    def _key(self, owner_hash: str) -> dict[str, Any]:
        return {"PK": {"S": keys.owner_pk(owner_hash)}, "SK": {"S": keys.META}}

    def exists(self, owner_hash: str) -> bool:
        resp = self._ddb.get_item(
            TableName=self._table,
            Key=self._key(owner_hash),
            ProjectionExpression="PK",
            ConsistentRead=True,
        )
        return "Item" in resp

    def create(self, owner_hash: str) -> bool:
        """A14. Returns False if the owner already existed (the item is left unchanged)."""
        now = now_iso()
        try:
            self._ddb.put_item(
                TableName=self._table,
                Item={
                    **self._key(owner_hash),
                    "entity": {"S": "owner"},
                    "createdAt": {"S": now},
                    "lastSeenAt": {"S": now},
                },
                ConditionExpression="attribute_not_exists(PK)",
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True


def make_owner_repository(settings: Settings) -> DynamoOwnerRepository:
    return DynamoOwnerRepository(settings)
