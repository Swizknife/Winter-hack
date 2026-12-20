# DATABASE.md — DynamoDB Schema and Access Patterns

| Field | Value |
|---|---|
| Owner | Member 2 (only M2 writes DynamoDB access code: `backend/app/repositories/`) |
| Infra provisioning | Member 4 (Terraform) |
| Related | [INTEGRATION_CONTRACT.md](INTEGRATION_CONTRACT.md) §5, §8.1 |

---

## 1. Design decision: one table, one GSI

The access patterns are few and are all keyed by job or by owner. A single table:
- keeps transactions possible (a recipe version and job META in one `TransactWriteItems`),
- means one Terraform resource,
- needs no joins.

Large evidence (transcripts, frames manifest, observations, evidence bundle) is stored **in S3 as JSON**, because of the DynamoDB 400 KB item limit and to avoid paying for read capacity on big blobs. DynamoDB holds only metadata and pointers.

**Rejected alternatives:**
- **SQLite locally.** Two persistence implementations would drift ([CHANGELOG.md](../CHANGELOG.md) entry 1).
- **Separate tables per entity.** No access pattern needs them, and they would break the transactional version write.

## 2. Table definition

| Property | Value |
|---|---|
| Name | `andaaz-${ENV}` (env var `JOBS_TABLE`) |
| Billing | On-demand (PAY_PER_REQUEST) |
| Keys | `PK` (S), `SK` (S) |
| GSI1 | `GSI1PK` (S), `GSI1SK` (S), projection ALL |
| TTL attribute | `ttl` (epoch seconds), retention backstop |
| PITR | Enabled |
| Encryption | AWS-owned key (default) |

## 3. Item types

### 3.1 Job

| Attribute | Type | Notes |
|---|---|---|
| `PK` | `JOB#<jobId>` | |
| `SK` | `META` | |
| `GSI1PK` | `OWNER#<ownerHash>` | ownerHash = SHA-256 hex of the owner token |
| `GSI1SK` | `CREATED#<createdAt ISO>` | Sorted listing |
| `entity` | `"job"` | |
| `status` | S | `JobStatus` |
| `stageProgress` | M | `{stageName: {state, startedAt, finishedAt, detail}}` |
| `error` | M \| NULL | `JobError` |
| `attempts` | N | |
| `currentRecipeVersion` | N \| NULL | |
| `consent` | M | |
| `media` | M | |
| `languageHint` | S | |
| `ownerHash` | S | Never returned by the API |
| `leaseOwner` | S \| NULL | Worker id |
| `leaseExpiresAt` | N \| NULL | Epoch seconds |
| `artifacts` | M | `{stageName: [s3Key...]}` pointers |
| `createdAt`, `updatedAt` | S | ISO UTC |
| `ttl` | N | createdAt + `RETENTION_DAYS` |

### 3.2 Recipe version

| Attribute | Type | Notes |
|---|---|---|
| `PK` | `JOB#<jobId>` | |
| `SK` | `RECIPE#v<5-digit version>` | e.g. `RECIPE#v00002`, sorts lexically |
| `entity` | `"recipe"` | |
| `version`, `parentVersion` | N | |
| `createdBy` | S | `pipeline` \| `user` |
| `changeSummary` | S | |
| `openClarifications` | N | For version-list display |
| `body` | S | Recipe JSON (camelCase), if under 300 KB |
| `bodyS3Key` | S | Otherwise `jobs/{id}/artifacts/recipe_v{n}.json` |
| `createdAt` | S | |
| `ttl` | N | Same as the job |

### 3.3 Owner

| Attribute | Type | Notes |
|---|---|---|
| `PK` | `OWNER#<ownerHash>` | |
| `SK` | `META` | |
| `entity` | `"owner"` | |
| `createdAt`, `lastSeenAt` | S | |
| `jobCountWindow` | M | `{windowStart, count}` for the per-hour job-creation rate limit |

## 4. Access patterns

| # | Pattern | Operation | Key condition / expression |
|---|---|---|---|
| A1 | Create job | `PutItem` | `attribute_not_exists(PK)` |
| A2 | Get job (worker) | `GetItem` | `PK=JOB#id, SK=META` |
| A3 | Get job for owner (API) | `GetItem`, then compare `ownerHash` | Mismatch → treat as not found (404) |
| A4 | List my jobs | `Query` GSI1 | `GSI1PK=OWNER#h`, `ScanIndexForward=false`, `Limit`, `ExclusiveStartKey` → opaque cursor (base64 JSON) |
| A5 | Transition status | `UpdateItem` | `ConditionExpression: #s = :expected`; sets `status`, `updatedAt`, optional `error` |
| A6 | Claim job (worker) | `UpdateItem` | `#s = :queued OR (#s IN (:active...) AND leaseExpiresAt < :now)`; sets `leaseOwner`, `leaseExpiresAt`, status `TRANSCRIBING` if it was QUEUED |
| A7 | Renew lease | `UpdateItem` | `leaseOwner = :me` |
| A8 | Update stage progress | `UpdateItem` | `SET stageProgress.#stage = :info` (the map must already exist: created with all stages `pending` at A1) |
| A9 | Increment attempts | `UpdateItem` | `ADD attempts :one`, `ReturnValues=UPDATED_NEW` |
| A10 | Save recipe version | `TransactWriteItems` | Put `RECIPE#vN` with `attribute_not_exists(SK)` **plus** Update META `SET currentRecipeVersion=:n` with condition `currentRecipeVersion = :expected` (or `attribute_not_exists`/NULL for v1). A cancelled transaction (ConditionalCheckFailed) → `version_conflict` |
| A11 | Get recipe (current or a specific version) | `GetItem` | `SK=RECIPE#v{n}` (n from META when not given) |
| A12 | List versions | `Query` | `PK=JOB#id, begins_with(SK, "RECIPE#")`, projection without `body` |
| A13 | Delete job | `Query` PK → `BatchWriteItem` deletes (25 per batch, retry unprocessed) | Then S3 `delete_prefix("jobs/{id}/")` |
| A14 | Get/create owner | `GetItem` / `PutItem` | `attribute_not_exists(PK)` |
| A15 | Rate limit increment | `UpdateItem` on owner | Same clock-hour window and `count < limit` → `SET jobCountWindow.count = count + 1`; else, if the window is missing or older → `SET jobCountWindow = {windowStart, count: 1}`. Both conditional, so concurrent creations never exceed the limit |
| A16 | Count active jobs for owner | `Query` GSI1 with `FilterExpression #s IN (:active...)` | Bounded by the owner's job count (small) |

There are no Scans in application code. The DLQ inspection script reads SQS, not DynamoDB.

## 5. Consistency, locking and races

| Concern | Mechanism |
|---|---|
| Double start | A5 conditional `CREATED→UPLOADED`; the loser reads and returns the current job |
| Two workers, same job | A6 lease claim; only one wins; lease renewed every 60 s by heartbeat (lease 300 s) |
| Concurrent edits | A10 optimistic locking on `currentRecipeVersion` (409 `version_conflict`) |
| Read-after-write | API reads after its own writes use `ConsistentRead=True` on `GetItem` (A2/A3/A11) |
| GSI listing | Eventually consistent. A new job may take less than 1 s to appear in the list, which is acceptable |
| Pessimistic or distributed locks | Not used. Conditional writes are enough |

## 5a. Implementation notes (M2)

- Lease attributes (`leaseOwner`, `leaseExpiresAt`) are **removed**, never set to NULL, whenever a job leaves the worker states (QUEUED…VALIDATING), so A6's "no live lease" test is `attribute_not_exists(leaseExpiresAt) OR leaseExpiresAt < :now`, and a retried job is claimable at once.
- A6 is two conditional updates: QUEUED → TRANSCRIBING with the lease, else re-take an expired lease on a running job without changing its status.
- `mark_uploaded` is A5 for `POST /start`: CREATED → UPLOADED and the probed `media` in one conditional write. `revert_enqueue` (QUEUED → UPLOADED, conditional on QUEUED) undoes a failed enqueue.
- The list cursor is base64url JSON of the GSI1 `LastEvaluatedKey`; a cursor whose `GSI1PK` is not the caller's owner is rejected (400).
- The moto test table is `backend/tests/repositories/conftest.py::create_table`, kept equal to `infra/terraform/dynamodb.tf`.

## 6. Retention and deletion

- `DELETE /jobs/{id}` deletes immediately: all items under `JOB#id`, then every S3 object under `jobs/{id}/` (original, normalized, audio, frames, transcribe output, artifacts, exports).
- `ttl` handles DynamoDB items. S3 lifecycle expiration on `jobs/` (`RETENTION_DAYS`) is the backstop for media. `scripts/purge_expired.py` (M4) reconciles orphaned S3 prefixes whose job item has expired.
- Deletion is verified by an integration test (moto): after DELETE, `Query PK` returns 0 items and `list_objects_v2(Prefix=jobs/{id}/)` returns 0.

## 7. Schema versioning and migrations

- Items carry `entity`. If an item shape changes incompatibly, add `schemaVersion` (N) and give the repository a reader that upgrades on read. No data-migration job is needed for the MVP, because the dataset is demo-scale and recreatable.
- Changes to item shapes follow the contract change process ([INTEGRATION_CONTRACT.md §11](INTEGRATION_CONTRACT.md#11-contract-change-process)).

## 8. Local and test setup

- **Unit and integration tests:** `moto` `mock_aws`. A fixture creates the table with the GSI exactly as Terraform does (M2 keeps `backend/tests/conftest.py::create_table` aligned with `infra/terraform/dynamodb.tf`; M4 reviews).
- **Demo:** real DynamoDB on-demand in the team's AWS account, created by `infra/terraform`.
