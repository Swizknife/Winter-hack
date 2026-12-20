"""DynamoDB JobRepository: the only job/recipe DynamoDB code in the repo. Owner: M2.

Implements INTEGRATION_CONTRACT §8.1 `JobRepository` with access patterns A1-A13 and A16 of
docs/DATABASE.md. Owner items (A14/A15) belong to `repositories/owners.py` (M2.3).

Conventions:
- Job attributes are stored camelCase at the top level of the META item, next to the keys and
  the internal attributes (`ownerHash`, `leaseOwner`, `leaseExpiresAt`, `artifacts`, `ttl`),
  which are never returned in a `Job`.
- Lease attributes are REMOVEd (never set to NULL) whenever a job leaves the worker-run states,
  so "no live lease" is `attribute_not_exists(leaseExpiresAt) OR leaseExpiresAt < :now`.
- Reads that follow a write use `ConsistentRead=True`. No Scans.
"""

from __future__ import annotations

import hmac
import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from backend.app.adapters.aws.clients import client
from backend.app.adapters.factory import make_object_store
from backend.app.contracts.enums import ClarificationStatus, JobStatus, StageName
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import (
    Job,
    JobError,
    JobList,
    MediaInfo,
    Recipe,
    RecipeVersionSummary,
    StageInfo,
)
from backend.app.contracts.ports import ObjectStore
from backend.app.contracts.state_machine import ACTIVE, InvalidStateTransition, check_transition
from backend.app.core.settings import Settings

from . import keys

# Statuses in which a worker holds (or may re-take) a lease. Claim A6 accepts these.
WORKER_STATES: frozenset[JobStatus] = frozenset(
    {
        JobStatus.QUEUED,
        JobStatus.TRANSCRIBING,
        JobStatus.EXTRACTING,
        JobStatus.ANALYZING,
        JobStatus.VALIDATING,
    }
)
_RUNNING = WORKER_STATES - {JobStatus.QUEUED}
INLINE_BODY_LIMIT = 300 * 1024  # bytes; larger bodies go to S3 (DATABASE.md §3.2)
MAX_PAGE = 100
_BATCH = 25
_BATCH_RETRIES = 5
_JOB_FIELDS = frozenset(f.alias or n for n, f in Job.model_fields.items())
_NO_LIVE_LEASE = "(attribute_not_exists(leaseExpiresAt) OR leaseExpiresAt < :now)"

_ser = TypeSerializer()
_deser = TypeDeserializer()


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _to_dynamo(value: Any) -> dict[str, Any]:
    """Plain JSON value -> low-level attribute value (floats become Decimal)."""
    out: dict[str, Any] = dict(_ser.serialize(json.loads(json.dumps(value), parse_float=Decimal)))
    return out


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | set):
        return [_plain(v) for v in value]
    return value


def _from_dynamo(item: dict[str, Any]) -> dict[str, Any]:
    return {k: _plain(_deser.deserialize(v)) for k, v in item.items()}


def _vals(**values: Any) -> dict[str, Any]:
    return {f":{k}": _to_dynamo(v) for k, v in values.items()}


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


def _job_from_item(item: dict[str, Any]) -> Job:
    data = _from_dynamo(item)
    return Job.model_validate({k: v for k, v in data.items() if k in _JOB_FIELDS})


def _not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, "Job not found.")


class DynamoJobRepository:
    def __init__(
        self, settings: Settings, ddb: Any | None = None, store: ObjectStore | None = None
    ) -> None:
        self._table = settings.table_name
        self._retention_s = settings.retention_days * 86_400
        self._ddb = ddb or client("dynamodb", settings)
        self._store: ObjectStore = store or make_object_store(settings)

    # ------------------------------------------------------------------ helpers
    def _key(self, job_id: str, sk: str = keys.META) -> dict[str, Any]:
        return {"PK": {"S": keys.job_pk(job_id)}, "SK": {"S": sk}}

    def _get_meta(self, job_id: str) -> dict[str, Any] | None:
        resp = self._ddb.get_item(TableName=self._table, Key=self._key(job_id), ConsistentRead=True)
        item: dict[str, Any] | None = resp.get("Item")
        return item

    def _ttl_for(self, created_at: str) -> int:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        return int(created.timestamp()) + self._retention_s

    # ------------------------------------------------------------------ A1
    def create(self, job: Job, owner_hash: str) -> None:
        body = job.model_dump(by_alias=True, mode="json")
        item = {k: _to_dynamo(v) for k, v in body.items()}
        item.update(
            {
                **self._key(job.id),
                "GSI1PK": {"S": keys.owner_pk(owner_hash)},
                "GSI1SK": {"S": keys.created_sk(job.created_at)},
                "entity": {"S": "job"},
                "ownerHash": {"S": owner_hash},
                "artifacts": {"M": {}},
                "ttl": {"N": str(self._ttl_for(job.created_at))},
            }
        )
        try:
            self._ddb.put_item(
                TableName=self._table, Item=item, ConditionExpression="attribute_not_exists(PK)"
            )
        except ClientError as exc:
            if _code(exc) == "ConditionalCheckFailedException":
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR, "Could not create the job.", retryable=True
                ) from None
            raise

    # ------------------------------------------------------------------ A2 / A3
    def get(self, job_id: str) -> Job | None:
        item = self._get_meta(job_id)
        return _job_from_item(item) if item else None

    def get_for_owner(self, job_id: str, owner_hash: str) -> Job | None:
        item = self._get_meta(job_id)
        if not item or not hmac.compare_digest(item["ownerHash"]["S"], owner_hash):
            return None  # another owner's job is indistinguishable from a missing one
        return _job_from_item(item)

    # ------------------------------------------------------------------ A4 / A16
    def list_for_owner(self, owner_hash: str, limit: int, cursor: str | None) -> JobList:
        kwargs: dict[str, Any] = {
            "TableName": self._table,
            "IndexName": keys.GSI1,
            "KeyConditionExpression": "GSI1PK = :o",
            "ExpressionAttributeValues": {":o": {"S": keys.owner_pk(owner_hash)}},
            "ScanIndexForward": False,
            "Limit": max(1, min(limit, MAX_PAGE)),
        }
        if cursor:
            kwargs["ExclusiveStartKey"] = keys.decode_cursor(cursor, owner_hash)
        resp = self._ddb.query(**kwargs)
        last = resp.get("LastEvaluatedKey")
        return JobList(
            items=[_job_from_item(i) for i in resp.get("Items", [])],
            next_cursor=keys.encode_cursor(last) if last else None,
        )

    def count_active_for_owner(self, owner_hash: str) -> int:
        statuses = sorted(s.value for s in ACTIVE)
        names = {f":s{i}": {"S": s} for i, s in enumerate(statuses)}
        kwargs: dict[str, Any] = {
            "TableName": self._table,
            "IndexName": keys.GSI1,
            "KeyConditionExpression": "GSI1PK = :o",
            "FilterExpression": f"#s IN ({', '.join(names)})",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {":o": {"S": keys.owner_pk(owner_hash)}, **names},
            "Select": "COUNT",
        }
        total = 0
        while True:
            resp = self._ddb.query(**kwargs)
            total += int(resp.get("Count", 0))
            if "LastEvaluatedKey" not in resp:
                return total
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # ------------------------------------------------------------------ A5
    def transition(
        self, job_id: str, expected: JobStatus, new: JobStatus, *, error: JobError | None = None
    ) -> Job:
        check_transition(expected, new)
        update = "SET #s = :new, updatedAt = :now, #e = :err"
        if new not in _RUNNING:
            update += " REMOVE leaseOwner, leaseExpiresAt"
        err = error.model_dump(by_alias=True, mode="json") if error else None
        try:
            resp = self._ddb.update_item(
                TableName=self._table,
                Key=self._key(job_id),
                UpdateExpression=update,
                ConditionExpression="#s = :expected",
                ExpressionAttributeNames={"#s": "status", "#e": "error"},
                ExpressionAttributeValues=_vals(
                    new=new.value, now=now_iso(), err=err, expected=expected.value
                ),
                ReturnValues="ALL_NEW",
                ReturnValuesOnConditionCheckFailure="ALL_OLD",
            )
        except ClientError as exc:
            if _code(exc) != "ConditionalCheckFailedException":
                raise
            old: dict[str, Any] | None = exc.response.get("Item")  # type: ignore[assignment]
            if not old:
                raise _not_found() from None
            raise InvalidStateTransition(JobStatus(old["status"]["S"]), new) from None
        return _job_from_item(resp["Attributes"])

    def mark_uploaded(self, job_id: str, media: MediaInfo) -> Job:
        """A5 for POST /start: CREATED -> UPLOADED and the probed media fields, in one write."""
        check_transition(JobStatus.CREATED, JobStatus.UPLOADED)
        try:
            resp = self._ddb.update_item(
                TableName=self._table,
                Key=self._key(job_id),
                UpdateExpression="SET #s = :new, updatedAt = :now, media = :media",
                ConditionExpression="#s = :expected",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues=_vals(
                    new=JobStatus.UPLOADED.value,
                    now=now_iso(),
                    media=media.model_dump(by_alias=True, mode="json"),
                    expected=JobStatus.CREATED.value,
                ),
                ReturnValues="ALL_NEW",
                ReturnValuesOnConditionCheckFailure="ALL_OLD",
            )
        except ClientError as exc:
            if _code(exc) != "ConditionalCheckFailedException":
                raise
            old: dict[str, Any] | None = exc.response.get("Item")  # type: ignore[assignment]
            if not old:
                raise _not_found() from None
            raise InvalidStateTransition(
                JobStatus(old["status"]["S"]), JobStatus.UPLOADED
            ) from None
        return _job_from_item(resp["Attributes"])

    def revert_enqueue(self, job_id: str) -> None:
        """Compensation for a failed enqueue (API.md §2.3): QUEUED -> UPLOADED, only if still
        QUEUED. Deliberately outside ALLOWED: no message exists, so no worker can own the job.
        Proposed for the state machine on a contract branch (see backend/m2-work.md)."""
        try:
            self._ddb.update_item(
                TableName=self._table,
                Key=self._key(job_id),
                UpdateExpression="SET #s = :up, updatedAt = :now",
                ConditionExpression="#s = :queued",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues=_vals(
                    up=JobStatus.UPLOADED.value, now=now_iso(), queued=JobStatus.QUEUED.value
                ),
            )
        except ClientError as exc:
            if _code(exc) != "ConditionalCheckFailedException":
                raise

    # ------------------------------------------------------------------ A6 / A7
    def claim(self, job_id: str, worker_id: str, lease_s: int) -> Job | None:
        """Take the lease. QUEUED moves to TRANSCRIBING; a running job is re-taken only when its
        lease has expired. Nobody, not even the holder, re-claims a live lease."""
        now = int(time.time())
        common = {"owner": worker_id, "exp": now + lease_s, "now": now, "ts": now_iso()}
        running = sorted(s.value for s in _RUNNING)
        attempts: list[tuple[str, str, dict[str, Any]]] = [
            (
                "SET leaseOwner = :owner, leaseExpiresAt = :exp, updatedAt = :ts, #s = :tr",
                f"#s = :queued AND {_NO_LIVE_LEASE}",
                _vals(queued=JobStatus.QUEUED.value, tr=JobStatus.TRANSCRIBING.value, **common),
            ),
            (
                "SET leaseOwner = :owner, leaseExpiresAt = :exp, updatedAt = :ts",
                f"#s IN ({', '.join(f':r{i}' for i in range(len(running)))}) AND {_NO_LIVE_LEASE}",
                {**_vals(**common), **{f":r{i}": {"S": s} for i, s in enumerate(running)}},
            ),
        ]
        for update, condition, values in attempts:
            try:
                resp = self._ddb.update_item(
                    TableName=self._table,
                    Key=self._key(job_id),
                    UpdateExpression=update,
                    ConditionExpression=condition,
                    ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues=values,
                    ReturnValues="ALL_NEW",
                )
            except ClientError as exc:
                if _code(exc) != "ConditionalCheckFailedException":
                    raise
                continue
            return _job_from_item(resp["Attributes"])
        return None

    def renew_lease(self, job_id: str, worker_id: str, lease_s: int) -> bool:
        try:
            self._ddb.update_item(
                TableName=self._table,
                Key=self._key(job_id),
                UpdateExpression="SET leaseExpiresAt = :exp",
                ConditionExpression="leaseOwner = :me",
                ExpressionAttributeValues=_vals(me=worker_id, exp=int(time.time()) + lease_s),
            )
        except ClientError as exc:
            if _code(exc) == "ConditionalCheckFailedException":
                return False
            raise
        return True

    # ------------------------------------------------------------------ A8 / A9
    def set_stage(self, job_id: str, stage: StageName, info: StageInfo) -> None:
        try:
            self._ddb.update_item(
                TableName=self._table,
                Key=self._key(job_id),
                UpdateExpression="SET stageProgress.#stage = :info, updatedAt = :now",
                ConditionExpression="attribute_exists(PK)",
                ExpressionAttributeNames={"#stage": stage.value},
                ExpressionAttributeValues=_vals(
                    info=info.model_dump(by_alias=True, mode="json"), now=now_iso()
                ),
            )
        except ClientError as exc:
            if _code(exc) == "ConditionalCheckFailedException":
                raise _not_found() from None
            raise

    def increment_attempts(self, job_id: str) -> int:
        try:
            resp = self._ddb.update_item(
                TableName=self._table,
                Key=self._key(job_id),
                UpdateExpression="ADD attempts :one",
                ConditionExpression="attribute_exists(PK)",
                ExpressionAttributeValues={":one": {"N": "1"}},
                ReturnValues="UPDATED_NEW",
            )
        except ClientError as exc:
            if _code(exc) == "ConditionalCheckFailedException":
                raise _not_found() from None
            raise
        return int(resp["Attributes"]["attempts"]["N"])

    # ------------------------------------------------------------------ A10-A12
    def put_recipe_version(self, recipe: Recipe, expected_current: int | None) -> None:
        """Write RECIPE#vN and move META.currentRecipeVersion in one transaction.

        `expected_current` is the version the caller started from (None for v1). A concurrent
        writer, or a stale expectation, raises 409 `version_conflict` with `currentVersion`."""
        if recipe.version != (expected_current or 0) + 1:
            raise ValueError("recipe.version must be expected_current + 1")
        meta = self._get_meta(recipe.job_id)
        if meta is None:
            raise _not_found()
        body = recipe.model_dump_json(by_alias=True)
        item: dict[str, Any] = {
            **self._key(recipe.job_id, keys.recipe_sk(recipe.version)),
            "entity": {"S": "recipe"},
            "version": {"N": str(recipe.version)},
            "parentVersion": _to_dynamo(recipe.parent_version),
            "createdBy": {"S": recipe.created_by.value},
            "changeSummary": _to_dynamo(recipe.change_summary),
            "openClarifications": {
                "N": str(sum(c.status is ClarificationStatus.OPEN for c in recipe.clarifications))
            },
            "createdAt": {"S": recipe.created_at},
            "ttl": meta["ttl"],
        }
        if len(body.encode()) <= INLINE_BODY_LIMIT:
            item["body"] = {"S": body}
        else:
            key = keys.recipe_body_key(recipe.job_id, recipe.version)
            self._store.put_json(key, recipe)
            item["bodyS3Key"] = {"S": key}
        if expected_current is None:
            condition = (
                "attribute_exists(PK) AND (attribute_not_exists(currentRecipeVersion)"
                " OR attribute_type(currentRecipeVersion, :null))"
            )
            values: dict[str, Any] = {":null": {"S": "NULL"}}
        else:
            condition = "currentRecipeVersion = :expected"
            values = {":expected": {"N": str(expected_current)}}
        values.update({":n": {"N": str(recipe.version)}, ":now": {"S": now_iso()}})
        try:
            self._ddb.transact_write_items(
                TransactItems=[
                    {
                        "Put": {
                            "TableName": self._table,
                            "Item": item,
                            "ConditionExpression": "attribute_not_exists(SK)",
                        }
                    },
                    {
                        "Update": {
                            "TableName": self._table,
                            "Key": self._key(recipe.job_id),
                            "UpdateExpression": "SET currentRecipeVersion = :n, updatedAt = :now",
                            "ConditionExpression": condition,
                            "ExpressionAttributeValues": values,
                        }
                    },
                ]
            )
        except ClientError as exc:
            if _code(exc) != "TransactionCanceledException":
                raise
            current = self.get(recipe.job_id)
            raise ApiError(
                ErrorCode.VERSION_CONFLICT,
                "This recipe was changed elsewhere. Reload and try again.",
                details={"currentVersion": current.current_recipe_version if current else None},
            ) from None

    def get_recipe(self, job_id: str, version: int | None = None) -> Recipe | None:
        if version is None:
            job = self.get(job_id)
            if job is None or job.current_recipe_version is None:
                return None
            version = job.current_recipe_version
        if version < 1 or version > 99_999:
            return None
        resp = self._ddb.get_item(
            TableName=self._table,
            Key=self._key(job_id, keys.recipe_sk(version)),
            ConsistentRead=True,
        )
        item = resp.get("Item")
        if not item:
            return None
        if "body" in item:
            return Recipe.model_validate_json(item["body"]["S"])
        return Recipe.model_validate(self._store.get_json(item["bodyS3Key"]["S"]))

    def list_recipe_versions(self, job_id: str) -> list[RecipeVersionSummary]:
        kwargs: dict[str, Any] = {
            "TableName": self._table,
            "KeyConditionExpression": "PK = :pk AND begins_with(SK, :r)",
            "ProjectionExpression": (
                "version, parentVersion, createdBy, changeSummary, createdAt, openClarifications"
            ),
            "ExpressionAttributeValues": {
                ":pk": {"S": keys.job_pk(job_id)},
                ":r": {"S": keys.RECIPE_PREFIX},
            },
            "ConsistentRead": True,
        }
        out: list[RecipeVersionSummary] = []
        while True:
            resp = self._ddb.query(**kwargs)
            out.extend(RecipeVersionSummary.model_validate(_from_dynamo(i)) for i in resp["Items"])
            if "LastEvaluatedKey" not in resp:
                return out
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # ------------------------------------------------------------------ A13
    def delete_job(self, job_id: str) -> None:
        """Delete every DynamoDB item under JOB#id. Idempotent. S3 cleanup
        (`delete_prefix("jobs/{id}/")`) is the deletion service's job, not the repository's."""
        kwargs: dict[str, Any] = {
            "TableName": self._table,
            "KeyConditionExpression": "PK = :pk",
            "ExpressionAttributeValues": {":pk": {"S": keys.job_pk(job_id)}},
            "ProjectionExpression": "PK, SK",
            "ConsistentRead": True,
        }
        item_keys: list[dict[str, Any]] = []
        while True:
            resp = self._ddb.query(**kwargs)
            item_keys.extend(resp["Items"])
            if "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        for i in range(0, len(item_keys), _BATCH):
            requests = [{"DeleteRequest": {"Key": k}} for k in item_keys[i : i + _BATCH]]
            for attempt in range(_BATCH_RETRIES):
                resp = self._ddb.batch_write_item(RequestItems={self._table: requests})
                requests = resp.get("UnprocessedItems", {}).get(self._table, [])
                if not requests:
                    break
                time.sleep(min(0.05 * 2**attempt, 1.0))
            else:
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR, "Could not delete the job.", retryable=True
                )


def make_job_repository(settings: Settings) -> DynamoJobRepository:
    """Entry point used by the API and M4's worker (`workers/main.py`)."""
    return DynamoJobRepository(settings)
