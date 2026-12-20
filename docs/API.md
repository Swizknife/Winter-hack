# API.md — ANDAAZ SE HTTP API Contract

| Field | Value |
|---|---|
| Owner | Member 2 |
| Consumer | Member 1 (via generated types) |
| Base path | `/api/v1` (same origin; Vite proxy in dev, Caddy in demo) |
| Machine-readable spec | `contracts/openapi.json`, exported from FastAPI by `python -m backend.scripts.export_openapi` |
| Models | [INTEGRATION_CONTRACT.md §5](INTEGRATION_CONTRACT.md#5-shared-models-python-canonical) |

The PDF's proposed endpoints (p.14) are all kept. Additions are marked **(added)** and logged in [CHANGELOG.md](../CHANGELOG.md).

---

## 1. Cross-cutting rules

| Rule | Detail |
|---|---|
| Auth | Anonymous **owner token**. `POST /sessions` sets cookie `andaaz_owner` (32 random bytes, base64url), `HttpOnly; SameSite=Strict; Path=/api; Max-Age=31536000`, plus `Secure` when served over HTTPS. The server stores only `sha256(token)` |
| Ownership | Every `/jobs/{id}*` route loads the job and compares `ownerHash`. A mismatch returns **404 `not_found`**, never 403 |
| CSRF | SameSite=Strict, plus an `Origin` header check against `APP_ORIGIN` on every non-GET. Requests with a missing or mismatched Origin → 403 `invalid_request` |
| CORS | **Disabled** (same origin). No `Access-Control-Allow-*` headers |
| Content type | `application/json; charset=utf-8` for requests and responses, except export downloads |
| Casing | camelCase JSON |
| Errors | Envelope and codes as in [INTEGRATION_CONTRACT.md §7](INTEGRATION_CONTRACT.md#7-error-envelope-and-codes) |
| Request id | `X-Request-Id` is generated (ULID) if absent, echoed in the response and included in `error.requestId` and logs |
| Rate limits | `POST /jobs`: `RATE_LIMIT_JOBS_PER_HOUR` per owner (default 10), and at most `MAX_ACTIVE_JOBS_PER_OWNER` (default 2) jobs in ACTIVE states. All routes: 120 requests/min per owner (token bucket, in-process). 429 + `Retry-After` |
| Body size | Maximum JSON body 256 KB (`invalid_request` above it) |
| Timeouts | The API never waits more than 15 s on a downstream call (the ffprobe timeout is 10 s) |
| Logging | Logs the method, route template (not the raw path with IDs), status, latency and request ID. **Never** logs cookies, presigned URLs, transcripts or recipe text |

## 2. Endpoints

### 2.1 `POST /api/v1/sessions` **(added)**
Creates an anonymous owner, or reuses the current one if a valid cookie is present.
- **Response 200:** `{ "ownerCreated": true|false }` plus `Set-Cookie`.
- **Idempotent:** with a valid cookie, it returns `ownerCreated: false` and does not rotate the token.

### 2.2 `POST /api/v1/jobs`
Creates a job and returns a presigned upload URL.
- **Request:** `CreateJobRequest`
  ```json
  { "consent": true, "consentVersion": "2026-12-v1", "filename": "dadi-halwa.mp4",
    "contentType": "video/mp4", "sizeBytes": 48211234, "languageHint": "hi-en" }
  ```
- **Validation:**
  - `consent` must be `true`, otherwise 400 `invalid_request`.
  - `contentType` must be in the allow-list, otherwise 422 `unsupported_codec`.
  - `sizeBytes` must be at most `MAX_UPLOAD_MB`, otherwise 413 `media_too_large`.
  - `filename` is sanitized: basename only, characters `[A-Za-z0-9._ -]`, at most 200 characters.
  - The per-owner rate limit applies.
- **Effect:** `Job{status: CREATED}`, object key `jobs/{id}/source/original.{mp4|mov}`. The key is chosen by the server; the filename never becomes part of the key.
- **Response 201:** `CreateJobResponse`. `uploadUrl` is a presigned PUT valid for `PRESIGN_TTL_S` (600 s), and `uploadHeaders` holds `{"Content-Type": "<contentType>"}`, which the browser **must** send.

### 2.3 `POST /api/v1/jobs/{id}/start`
Validates the upload and enqueues processing exactly once.
- **Preconditions:** the job is owned by the caller, and `status == CREATED`. If it is already past CREATED, the endpoint returns **200 with the current job** (idempotent).
- **Validation steps:**
  1. `HeadObject`. Missing object → 409 `upload_missing` (retryable). Missing and job older than the TTL → 410 `upload_expired`.
  2. Actual size above the limit → 413 `media_too_large`. The object is also deleted.
  3. `ffprobe` on a presigned GET, with a 10 s timeout. If it is not a video or cannot be parsed → 422 `invalid_media`. Codec allow-list: video `h264|hevc|mpeg4|vp9`, audio `aac|mp3|opus|pcm_*` (a missing audio track is allowed but flagged), otherwise 422 `unsupported_codec`. Duration under `MIN_DURATION_S` → `media_too_short`, over `MAX_DURATION_S` → `media_too_long`.
- **Effect:**
  - `CREATED→UPLOADED`: `media.durationS`, `media.videoCodec` and `media.audioCodec` are set.
  - `UPLOADED→QUEUED`: one SQS message `{jobId, attempt: 1}` is sent.
  - If the enqueue fails after QUEUED was written, the API reverts the job to UPLOADED and returns 503 `internal_error` (retryable). A later `start` retries from UPLOADED.
- **Response 202:** `Job`.

### 2.4 `GET /api/v1/jobs` **(added)**
- **Query:** `limit` (1–50, default 20), `cursor` (opaque).
- **Response 200:** `JobList`, newest first.

### 2.5 `GET /api/v1/jobs/{id}`
- **Response 200:** `Job` (status, stageProgress, error, retryability, attempts).
- **Polling:** the client polls about every 2 s while the status is in ACTIVE, and stops at NEEDS_REVIEW, READY, FAILED or CANCELLED. The response sets `Cache-Control: no-store`.

### 2.6 `GET /api/v1/jobs/{id}/media` **(added)**
Short-lived playback URLs.
- **Response 200:** `MediaUrls`. `videoUrl` points to the normalized MP4 if it exists, otherwise to the original. `frameUrls` covers frames referenced by the current recipe's checkpoints and evidence, capped at 200. Expiry is `PRESIGN_TTL_S`.
- The client re-fetches the URLs when `expiresAt` is less than 60 s away.

### 2.7 `POST /api/v1/jobs/{id}/retry` **(added)**
- **Precondition:** `status == FAILED && error.retryable && attempts < MAX_ATTEMPTS`. Otherwise 409 `invalid_state_transition`.
- **Effect:** `FAILED→QUEUED`, enqueue `{jobId, attempt: attempts+1}`. Completed stages are skipped by the worker.
- **Response 202:** `Job`.

### 2.8 `POST /api/v1/jobs/{id}/cancel` **(added)**
- **Precondition:** status is not READY, FAILED or CANCELLED. Otherwise 409.
- **Effect:** `→CANCELLED`. The worker stops at the next stage boundary and deletes derived artifacts. The original video is kept until DELETE.
- **Response 200:** `Job`.

### 2.9 `GET /api/v1/jobs/{id}/recipe`
- **Query:** `version` (optional, defaults to the current version).
- **Precondition:** `currentRecipeVersion` is set. Otherwise 409 `invalid_state_transition`, with message "Recipe not ready".
- **Response 200:** `{ "recipe": Recipe, "evidence": Evidence[] }`. `evidence` contains only the items referenced by this version.

### 2.10 `GET /api/v1/jobs/{id}/recipe/versions` **(added)**
- **Response 200:** `{ "items": RecipeVersionSummary[] }`, newest first.

### 2.11 `PATCH /api/v1/jobs/{id}/answers`
Applies clarification answers and/or edits, and creates version `N+1`.
- **Request:** `AnswersRequest`
  ```json
  { "expectedVersion": 1,
    "answers": [ { "clarificationId": "c-01", "choice": "option", "optionId": "opt-2" } ],
    "edits": [ { "op": "update_step", "targetId": "s-02", "value": { "instructionEn": "Sauté the carrots in ghee until glossy." } } ],
    "finalize": false }
  ```
- **Answer semantics:**

  | `choice` | Effect on target |
  |---|---|
  | `option` | Target quantity = `option.quantity`, with status `confirmed`, `clarificationId` set and evidence kept |
  | `custom` | Target quantity = `customQuantity`, forced to status `confirmed` with `clarificationId` set. Validated by §5.4 |
  | `keep_approximate` | The estimated quantity stays as it is. The clarification becomes `answered` and non-blocking |
  | `unknown` | Target quantity becomes `{status: unknown}` |
  | `correct_text` | Replaces the target field (ingredient name, observation description). Provenance gains `user` |
  | `confirm` | Ingredient identity is confirmed. The clarification becomes answered with no value change |

- **Edit ops (`value` schema per op):**
  - `update_ingredient {name?, quantity?}`: a quantity change from the user must be `confirmed` (with an auto-created user clarification record) or `unknown`. A user can never create `observed`.
  - `update_step {instructionEn?, instructionOriginal?}`
  - `remove_ingredient`, `remove_step`
  - `add_ingredient {name, quantity}`: provenance `user`.
  - `reorder_steps {order: [stepId...]}`
  - `update_title {title}`

- **Consistency:** the service applies everything to a copy of the current version, updates every reference to an edited or removed ingredient in the steps, re-runs the deterministic recipe invariants ([INTEGRATION_CONTRACT.md §5.5](INTEGRATION_CONTRACT.md#55-recipe)), and writes `vN+1` with `createdBy: user` and a generated `changeSummary`.
- **Status:** if `finalize` is set, or if no blocking clarification remains open while the job is NEEDS_REVIEW, the job transitions to READY.
- **Errors:**
  - stale `expectedVersion` → 409 `version_conflict` with `details.currentVersion`,
  - unknown clarification or target → 400 `invalid_request`,
  - invariant violation → 422 `invalid_request` with `details.issues`.
- **Response 200:** `{ "recipe": Recipe (new version), "evidence": Evidence[], "job": Job }`.

### 2.12 `GET /api/v1/jobs/{id}/export`
- **Query:** `format=json|md` (default `json`), `version` (optional, defaults to the current version).
- **JSON:** the recipe plus referenced evidence (no URLs) plus a `provenanceLegend`.
- **Markdown:** a human-readable recipe. Each quantity is labelled `(observed)`, `(estimated)`, `(confirmed by you)` or `(unknown)`, and each step carries a time link `[00:35]`. Original-language text is kept.
- The export is written to `exports/recipe_v{n}.{ext}` and streamed with `Content-Disposition: attachment; filename="<slug>-v{n}.{ext}"`.
- **PDF:** produced by the frontend print view `/recipes/:id/print` ([CHANGELOG.md](../CHANGELOG.md) entry 4).
- **Errors:** 500 `export_failed` (retryable).

### 2.13 `DELETE /api/v1/jobs/{id}`
- **Effect:**
  - If the job is ACTIVE, it is first marked CANCELLED.
  - All DynamoDB items for the job and all S3 objects under `jobs/{id}/` are deleted.
  - The Transcribe job is deleted with `DeleteTranscriptionJob` (the name is stored in artifacts).
- **Response 204.** Deleting an already-deleted or unknown job → 404.

### 2.14 `GET /healthz`, `GET /readyz` **(added)**
Mounted at the root, outside `/api/v1`.
- `/healthz`: 200 `{status:"ok"}` (liveness; no dependencies checked).
- `/readyz`: checks configuration loaded, DynamoDB `DescribeTable`, S3 `HeadBucket` and SQS `GetQueueAttributes` (2 s timeout each). Returns 200, or 503 with the names of failing dependencies (no error details).

## 3. Example: full happy path

```
POST /api/v1/sessions                         → 200 Set-Cookie
POST /api/v1/jobs {consent:true,...}          → 201 {job:{id:"job_01..",status:"CREATED"}, uploadUrl, uploadHeaders}
PUT  <uploadUrl> (browser → S3)               → 200
POST /api/v1/jobs/job_01../start              → 202 {status:"QUEUED"}
GET  /api/v1/jobs/job_01..   (poll)           → TRANSCRIBING → EXTRACTING → ANALYZING → VALIDATING → NEEDS_REVIEW
GET  /api/v1/jobs/job_01../recipe             → 200 {recipe:{version:1,...}, evidence:[...]}
GET  /api/v1/jobs/job_01../media              → 200 {videoUrl, frameUrls}
PATCH /api/v1/jobs/job_01../answers {expectedVersion:1, answers:[c-01 → tbsp]} → 200 {recipe:{version:2}, job:{status:"READY"}}
GET  /api/v1/jobs/job_01../export?format=md   → 200 attachment
DELETE /api/v1/jobs/job_01..                  → 204
```

## 4. Frontend error mapping (for M1)

| Code | Message shown | Action offered |
|---|---|---|
| `invalid_media`, `unsupported_codec` | "We couldn't read this video. Try an MP4 or MOV recorded on a phone." | Choose another file |
| `media_too_large` | "This video is larger than {MAX} MB." | Choose another file |
| `media_too_long` / `media_too_short` | "Videos must be between 30 seconds and 5 minutes." | Choose another file |
| `upload_missing` | "Upload didn't finish." | Retry upload |
| `upload_expired` | "Upload link expired." | Start again |
| `transcription_failed`, `model_throttled`, `processing_failed` (retryable) | "Processing hit a problem at {stage}." | Retry |
| `version_conflict` | "This recipe changed elsewhere." | Reload, then re-apply unsaved edits |
| `rate_limited` | "You're making recipes quickly. Try again in {Retry-After}." | Wait |
| `not_found` | "This recipe doesn't exist or isn't yours." | Go to the cookbook |
| `internal_error` | "Something went wrong on our side." | Retry |

## 5. OpenAPI generation

- FastAPI route functions declare `response_model` and `responses={...: {"model": ErrorResponse}}` for every route.
- `python -m backend.scripts.export_openapi > contracts/openapi.json` (M2). CI regenerates the file and fails on diff.
- `npm run gen:api` (M1) runs `openapi-typescript ../contracts/openapi.json -o src/api/generated/schema.ts`. CI regenerates the types and fails on diff.

## 6. Implementation notes (M2, as built)

Where the code is more specific than, or differs from, the sections above. Open questions are tracked as O16–O19 in [backend/m2-work.md](../backend/m2-work.md).

| Topic | As implemented |
|---|---|
| API-only response models | `SessionResponse {ownerCreated}`, `RecipeVersionList {items}` and `AnswersResponse {recipe, evidence, job}` are defined in the API layer (not shared contract models). They appear in `contracts/openapi.json`. |
| Unsupported `contentType` on `POST /jobs` | 400 `invalid_request` (the contract's `CreateJobRequest.contentType` is a `Literal`), not 422 `unsupported_codec` (O19). |
| `429 rate_limited` | `details.reason` is `active_jobs`, `jobs_per_hour` or `requests_per_minute`; `details.retryAfterS` and the `Retry-After` header are always set. Sessions: 10 new per minute per client IP (right-most `X-Forwarded-For` entry, set by Caddy). Requests: 120 per minute per owner. Both limits are in-process (per uvicorn worker). |
| Hourly job limit | Clock-hour windows on the owner item (`jobCountWindow {windowStart, count}`), conditional writes only. |
| `POST /start` after a failed enqueue | The job returns to `UPLOADED` (503 `internal_error`, retryable). The next `start` retries from `UPLOADED` and still sends exactly one message (O18). |
| `Job.attempts` | Incremented by the API after each successful enqueue (`start` → 1, each `retry` → +1). The message carries the same number. |
| `POST /retry` enqueue failure | The job goes back to `FAILED` with its original error (503, retryable). |
| `GET /media` | 404 `not_found` before an upload exists. Frames: checkpoint frames first, then frames behind referenced evidence (directly or through a visual observation), at most 200. |
| `PATCH /answers` user quantities | `value.quantity` is `{amount?, unit? \| vagueUnit?, status}` with `status` `confirmed` or `unknown` (anything else → 400). A confirmed amount gets an auto-created, answered, non-blocking clarification `c-uNN` citing the ingredient's evidence. If the ingredient has no evidence (for example one the user added) a confirmed amount is refused with 422 (O16). |
| `PATCH /answers` other rules | Answering a closed clarification → 400. `remove_ingredient` / `remove_step` also drop clarifications about the removed item; steps are renumbered. After `reorder_steps` the "startS does not decrease" invariant is not applied (O17). `{expectedVersion, finalize: true}` alone writes no version and only moves NEEDS_REVIEW → READY. Answering or setting a quantity clears that ingredient's `notes`. |
| `GET /export` | Files are stored at `jobs/{id}/exports/recipe_v{n}.{json\|md}` (inside the job prefix, so DELETE removes them). The slug is the ASCII form of the title, or `recipe`. |
| `DELETE` | Order: cancel if active → delete Transcribe jobs `andaaz-{id}-a1..aN` (aws mode) → S3 `jobs/{id}/` → DynamoDB. A partial failure returns 503 (retryable) and leaves the job in place, so DELETE can be repeated. |
| Errors on every `/jobs/{id}*` route | 401 without a valid session, 404 for a malformed id, a missing job or another owner's job (tested over every route, discovered from the app). |
