# SECURITY.md — Security, Privacy and Vibe-Coding Failure Prevention

| Field | Value |
|---|---|
| Owner | Member 4 (security review lead) |
| Contributors | M1 (client), M2 (API), M3 (AI) |
| Related | [AGENTS.md](../AGENTS.md), [TESTING.md](TESTING.md), [API.md](API.md) |

---

## 1. Threat model (summary)

| Asset | Threats | Primary controls |
|---|---|---|
| Family cooking videos (personal, may show faces and homes) | Public exposure, access by another user, leaks via logs or URLs | Private S3, owner token, 404 on non-owned jobs, short presigned TTL, no URLs in logs |
| AWS account and credentials | Keys committed, keys in the browser, over-broad IAM | SSO profiles, gitleaks, least-privilege policies, no keys in the frontend |
| AI spend | Abuse, runaway loops, token blow-up | Rate limits, per-job call and token budgets, budget alarms |
| Recipe integrity | Prompt injection via speech, fabricated evidence | Untrusted-data wrapping, schema validation, code-assigned IDs, deterministic validator |
| Availability | Poison messages, infinite retries | DLQ, bounded retries, timeouts |

## 2. The 25 required risks

| # | Risk | Responsible | Prevention mechanism | Test | Verification checkpoint |
|---|---|---|---|---|---|
| 1 | API keys exposed in frontend code | M1 (M4 review) | Frontend calls only `/api/v1` and presigned URLs, with no AWS SDK in the bundle. `VITE_*` variables are documented as public. CI greps `dist/` for `AKIA`, `aws_secret`, `sk-`, `Bearer ` | `scripts/check_bundle_secrets.sh` in CI | #16 Security audit, G6 |
| 2 | Secrets committed to Git | M4 | `.gitignore` (`.env`, `*.pem`, `.aws/`) before the first commit. gitleaks pre-commit hook and CI job. SSO profiles instead of keys | CI `gitleaks detect` on every PR | G0, every PR |
| 3 | Missing authorization | M2 | Owner dependency on every `/jobs/{id}*` route compares `ownerHash`. 404 on mismatch | `tests/api/test_ownership.py` parametrized over **every** route with a second owner | #11, G4 |
| 4 | Insecure S3 access | M4 | Block Public Access (all 4), SSE-S3, bucket policy denies non-TLS (`aws:SecureTransport=false`), no public ACLs, presigned TTL 600 s | Terraform plan review. `aws s3api get-public-access-block` in the smoke script | G1 |
| 5 | Overly permissive CORS | M2, M4 | API: no CORS (same origin). S3 CORS: `AllowedOrigins=[APP_ORIGIN]`, methods `PUT, GET`, headers `Content-Type` | Test asserts no `Access-Control-Allow-Origin` on the API. Terraform asserts the S3 CORS rule | G1 |
| 6 | Missing input validation | M2 | Strict Pydantic (`extra="forbid"`), body size limit, filename sanitization, enum checks, path ID regex `^job_[0-9a-z]{26}$` | Fuzz-style tests with invalid bodies → 400/422 | G4 |
| 7 | Injection vulnerabilities | M2, M3 | No SQL. DynamoDB expressions use placeholders only. `subprocess` called with arg lists (never `shell=True`), and paths come from server-chosen keys. Prompt injection: transcript wrapped as data, outputs schema-checked | `test_no_shell_true` (grep in CI). `test_injection.py` (AI) | G3, G5 |
| 8 | Insecure upload handling | M2 | Server-chosen object keys, presigned PUT bound to `Content-Type`, size re-checked with HeadObject, ffprobe validation before enqueue, originals never served from the API host | `tests/api/test_start_validation.py` | G1 |
| 9 | Unvalidated media files | M2, M3 | ffprobe allow-list (container, codecs, duration). The worker normalizes with ffmpeg inside a container with CPU, memory and time limits | Tests with a renamed `.txt`, a corrupt mp4 and an audio-only file | G2 |
| 10 | Missing file-size limits | M1, M2 | Client pre-check + `CreateJobRequest.sizeBytes` limit + HeadObject actual size (delete the object if too large) | Test: 150 MB claim → 413; lying client → 413 at start | G1 |
| 11 | Missing rate limiting | M2 | Per-owner job creation/hour + active-job cap + per-owner requests/min. Session creation limited per IP (10/min) | `test_rate_limits.py` | G4 |
| 12 | Unrestricted AI model calls | M3 | `CallBudget` per job. Model calls only inside the worker. Consent required. IAM limits `bedrock:*` to the configured model ARNs | `test_budget.py` | G3 |
| 13 | Unbounded token consumption | M3 | `MAX_OUTPUT_TOKENS`, frame caps, input chunking, usage recorded in `metrics.json`, AWS Budgets alerts | Budget test asserts cumulative tokens ≤ cap | G3, G5 |
| 14 | Duplicate background jobs | M2, M4 | Conditional `CREATED→UPLOADED`, single enqueue, lease-based claim, checkpointed stages | `test_duplicate_start.py`, `test_duplicate_delivery.py` | G2 |
| 15 | Missing timeouts | All | botocore `connect_timeout=5`, `read_timeout=MODEL_TIMEOUT_S` for Bedrock and 30 s for others. ffprobe 10 s. ffmpeg per-stage timeout. Transcribe polling cap. Frontend fetch AbortController 30 s | Test with a stubbed slow dependency → timeout error code | G2 |
| 16 | Infinite retries | M4 | botocore adaptive retries max 3, stage retries max 2, job `MAX_ATTEMPTS` 3, SQS maxReceiveCount 3 → DLQ | `test_retry_bounds.py` | G2 |
| 17 | Incorrect database access patterns | M2 | Only the M2 repository touches DynamoDB. No Scans. Access patterns documented ([DATABASE.md §4](DATABASE.md#4-access-patterns)) | CI grep: `boto3.client("dynamodb")`/`resource("dynamodb")` only under `repositories/` | #17 Code review |
| 18 | Race conditions | M2, M4 | Conditional writes, optimistic version locking, leases. No in-memory shared state between workers | Concurrency tests (threads calling start/answers simultaneously) | G5 |
| 19 | Missing error handling | All | Typed errors and the error envelope. A global exception handler maps unknown errors to `internal_error` with no details. UI maps every code | Test: unhandled exception → 500 envelope without a stack trace | G4 |
| 20 | Missing automated tests | All | Each handoff milestone lists tests. CI is required. Coverage reported (target ≥ 80 % on `contracts`, `repositories`, `services`, `pipeline/validation`, `workers`) | CI coverage report | Every gate |
| 21 | Uncontrolled AI-generated refactoring | All (M4 enforces) | [AGENTS.md](../AGENTS.md): edit only owned paths, no drive-by refactors, no contract edits outside `contract/*`, small PRs. CODEOWNERS + the CI ownership check | CI `scripts/check_ownership.py` (diff paths vs branch prefix) | Every PR |
| 22 | Fake success responses | All | No stubbed `200 OK` in production code paths. Fixture mode is explicit (`PIPELINE_MODE=fixture`), and responses are marked by a `source: "fixture"` transcript field. Fixture images are watermarked "FIXTURE" | Test: aws mode refuses to start with fakes. Review checklist item | G2, G6 |
| 23 | Hardcoded production data | All | Config only via Settings. Fixtures only under `contracts/fixtures`. CI grep for bucket or ARN literals in `backend/app` | CI grep | #17 |
| 24 | Missing deletion of derived media | M2, M4 | DELETE removes all of `jobs/{id}/` + DynamoDB items + the Transcribe job. Cancel removes derived artifacts. Lifecycle backstop. `purge_expired.py` | `test_delete_removes_everything.py` (moto) | G5 |
| 25 | Logging sensitive information | All (M4 owns the logger) | `core/logging.py` JSON logger with a redaction filter (presigned URL query strings, cookies, `Authorization`, fields named `text*`, `transcript*`, `translation*`). Stages log only metrics | `test_logging_redaction.py`. Grep of logs in E2E for `X-Amz-Signature` | G5, G6 |

## 3. IAM (least privilege)

**`andaaz-api` policy:**
- S3 `PutObject`, `GetObject`, `DeleteObject` and `ListBucket` on `arn:aws:s3:::${bucket}/jobs/*` (List with a prefix condition `jobs/`). Presigning happens under this identity.
- DynamoDB `GetItem`, `PutItem`, `UpdateItem`, `DeleteItem`, `Query`, `BatchWriteItem`, `TransactWriteItems` and `DescribeTable` on the table and `index/GSI1`.
- SQS `SendMessage` and `GetQueueAttributes` on the jobs queue.
- Transcribe `DeleteTranscriptionJob`.

**`andaaz-worker` policy:**
- S3 as for the API, plus `PutObject` for Transcribe output.
- DynamoDB as for the API, minus delete.
- SQS `ReceiveMessage`, `DeleteMessage`, `ChangeMessageVisibility` and `GetQueueAttributes`.
- Transcribe `StartTranscriptionJob`, `GetTranscriptionJob` and `GetVocabulary`.
- Bedrock `InvokeModel`, `InvokeModelWithResponseStream`, `Converse` and `ConverseStream`, limited to the configured foundation-model and inference-profile ARNs.

**`andaaz-eval` policy:** worker permissions plus S3 `eval/*` and the judge and eval-embedding model ARNs.

**Developers** assume these roles through their SSO profile. Nobody uses `AdministratorAccess` in day-to-day work, and the agents never receive broader credentials than the role they test.

## 4. Privacy controls

| Control | Implementation |
|---|---|
| Recording consent | Required checkbox. `consent{given, at, version}` stored. No job without it |
| Private objects | Block Public Access, private bucket, presigned only |
| Owner-linked authorization | Owner token hash on each job. 404 for non-owners |
| Short-lived URLs | `PRESIGN_TTL_S` = 600 s. Never logged, never stored |
| Secure deletion | DELETE removes media, frames, transcripts, artifacts, exports, versions and the Transcribe job |
| Retention | `RETENTION_DAYS` (default 30) via TTL + lifecycle + purge script |
| Restricted logging | Redaction filter. No content in logs |
| No secondary use | User videos are never used for evaluation or training. The eval set is recorded separately with its own consent |
| Data location | All processing stays in the configured AWS region. No third-party services |

## 5. Secure development rules (enforced via AGENTS.md and CI)

- Dependency pinning (lockfiles: `uv.lock`, `package-lock.json`). `pip-audit` and `npm audit --audit-level=high` in CI.
- No `eval`, no `shell=True`, and no `dangerouslySetInnerHTML` (transcripts are rendered as text).
- Security headers through Caddy: `Content-Security-Policy: default-src 'self'; img-src 'self' blob: https://*.amazonaws.com; media-src 'self' blob: https://*.amazonaws.com; connect-src 'self' https://*.amazonaws.com; frame-ancestors 'none'`, plus `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- Model output is untrusted. It is validated against the schema and checked by code before storage or display.

## 6. Incident response (local demo scale)

1. A leaked credential is suspected: deactivate it in IAM, rotate it, run `gitleaks` on the history, and if it was committed, rewrite history with the repo owner and force-push (team agreement required).
2. A cost spike: budget alarm → stop the workers (`docker compose stop worker`), purge the queue, inspect the DLQ and `metrics.json`.
3. A data exposure: delete the affected job, review the presigned-URL TTL and logs, and write a postmortem in `docs/postmortems/` (template in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)).

## 7. Evidence log (M4.9)

Status: **verified** = a test or check passes and is linked. **partial** = M4's half is verified, and another member's half is pending. **pending** = waiting on another member's code or on a real AWS run. G5 needs all 25 rows at verified.

| # | Status | Evidence so far | Still needed |
|---|---|---|---|
| 1 | pending | `scripts/check_bundle_secrets.sh` is wired into CI and catches a planted key | M1 `frontend/dist` build |
| 2 | verified | CI `secrets` job (gitleaks 8.21.2) is green on PR #1. `.gitignore` covers `.env`, `*.pem`, `.aws/` | – |
| 3 | pending | – | M2 `tests/api/test_ownership.py` |
| 4 | partial | `security_guards.py` #4 checks all 4 BPA flags, SSE, the TLS-only deny and BucketOwnerEnforced. `terraform validate` passes | `aws_smoke.py` against dev after `terraform apply` |
| 5 | partial | `security_guards.py` #5: S3 CORS = `[var.app_origin]`, PUT/GET/HEAD, no wildcard | M2 test: no ACAO header on the API |
| 6 | pending | – | M2 validation tests |
| 7 | partial | `security_guards.py` #7: no `shell=True` or `os.system` in `backend/app` or `scripts` | M3 `test_injection.py` |
| 8 | pending | – | M2 `test_start_validation.py` |
| 9 | partial | Compose worker limits: 2 CPU, 3 GB, read-only root, tmpfs `/work` | M2/M3 media tests |
| 10 | pending | – | M1/M2 size-limit tests |
| 11 | pending | – | M2 `test_rate_limits.py` |
| 12 | partial | IAM `bedrock:InvokeModel*` is limited to `var.bedrock_model_arns` (`iam.tf`) | M3 `test_budget.py`, IAM negative test on dev |
| 13 | partial | AWS Budgets alerts at 50/80/100 % (`budgets.tf`) | M3 token-cap test, budget alert check on dev |
| 14 | partial | Worker lease claim and checkpoint-skip tests (`backend/tests/workers/test_runner.py`) | M2 `test_duplicate_start.py` |
| 15 | partial | `security_guards.py` #15/16: connect 5 s, bounded read timeout | M2/M3 slow-dependency tests, frontend AbortController |
| 16 | verified | `security_guards.py` #15/16 (max_attempts 3, maxReceiveCount 3). Stage retry cap and poison guard tests in `backend/tests/workers/` | – |
| 17 | partial | `security_guards.py` #17: DynamoDB clients only under `backend/app/repositories/` | Code review once M2 lands |
| 18 | partial | Lease-lost and heartbeat tests (`test_runner.py`, `test_retry_heartbeat.py`) | M2 concurrency tests |
| 19 | pending | Worker writes a typed `JobError` with no stack trace (`test_runner.py`) | M2 global handler test |
| 20 | partial | CI runs pytest with a coverage report | Coverage ≥ 80 % once every package lands |
| 21 | verified | CI `ownership` job (`scripts/check_ownership.py` plus tests) is green on PR #1. CODEOWNERS present | Real GitHub handles in CODEOWNERS |
| 22 | partial | `Settings` refuses aws mode without model IDs or a queue URL (`test_settings.py`) | Fixture watermark / `source: "fixture"` check (M3) |
| 23 | partial | `security_guards.py` #23: no account ARNs, bucket names or queue URLs in `backend/app` | Review once M2/M3 land |
| 24 | partial | Cancel removes derived prefixes and keeps `source/` (`test_runner.py`). S3 lifecycle expiry | M2 `test_delete_removes_everything.py`, `purge_expired.py` |
| 25 | partial | `test_logging_redaction.py` (presigned URLs, keys, tokens, text fields) | E2E log grep for `X-Amz-Signature` |
