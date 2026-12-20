"""Owner items (DATABASE.md §3.3, A14 and A15). Owner: M2.

Only the SHA-256 hex of the owner token is ever stored. The per-hour job counter (A15)
lives in `take_job_slot`.
"""

from __future__ import annotations

import math
import time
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

    def take_job_slot(self, owner_hash: str, per_hour: int, now: float | None = None) -> int:
        """A15: count one job creation in the owner's current clock-hour window.

        Returns 0 when allowed, else whole seconds until the window resets. Both branches are
        conditional writes, so concurrent creations can never exceed `per_hour`."""
        now = time.time() if now is None else now
        window = int(now // 3600 * 3600)
        attempts = [
            (  # same window, still below the limit
                "SET jobCountWindow.#c = jobCountWindow.#c + :one",
                "jobCountWindow.windowStart = :ws AND jobCountWindow.#c < :lim",
            ),
            (  # first job of a new window
                "SET jobCountWindow = :fresh",
                "attribute_exists(PK) AND (attribute_not_exists(jobCountWindow)"
                " OR jobCountWindow.windowStart <> :ws)",
            ),
        ]
        values = {
            ":one": {"N": "1"},
            ":ws": {"N": str(window)},
            ":lim": {"N": str(per_hour)},
            ":fresh": {"M": {"windowStart": {"N": str(window)}, "count": {"N": "1"}}},
        }
        for update, condition in attempts:
            used = {k: v for k, v in values.items() if k in update or k in condition}
            try:
                self._ddb.update_item(
                    TableName=self._table,
                    Key=self._key(owner_hash),
                    UpdateExpression=update,
                    ConditionExpression=condition,
                    ExpressionAttributeNames={"#c": "count"} if "#c" in update else {},
                    ExpressionAttributeValues=used,
                )
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                    raise
                continue
            return 0
        return max(1, math.ceil(window + 3600 - now))


def make_owner_repository(settings: Settings) -> DynamoOwnerRepository:
    return DynamoOwnerRepository(settings)
