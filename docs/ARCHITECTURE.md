# ARCHITECTURE.md — ANDAAZ SE System Architecture

| Field | Value |
|---|---|
| Owner | Member 4 |
| Reviewers | M1, M2, M3 |
| Source | Reference PDF pp.3–9, 14 + approved plan |
| Related | [INTEGRATION_CONTRACT.md](INTEGRATION_CONTRACT.md), [AI_PIPELINE.md](AI_PIPELINE.md), [DATABASE.md](DATABASE.md), [API.md](API.md) |

---

## 1. Architectural principles

1. **Evidence first.** Every recipe fact traces to an utterance, frame or observation ID created by code. Models only cite IDs.
2. **Deterministic orchestration with bounded model calls.** The order of stages is fixed. There are no open-ended agent loops.
3. **Asynchronous processing.** No HTTP request runs a long job. API → SQS → worker.
4. **Idempotent, checkpointed stages.** A retry reuses saved artifacts and never repeats a paid model call that already succeeded.
5. **One timeline.** Normalized media is the single time reference for transcription, frames and playback.
6. **Contract first.** Pydantic is the only hand-written schema. OpenAPI and TypeScript types are generated from it.
7. **Simplest reliable infrastructure.** Docker Compose for the local demo, managed AWS services for the heavy lifting, and no Kubernetes.
8. **Privacy by default.** Private bucket, owner-scoped access, short-lived URLs, deletion of all derived data, and no content in logs.

## 2. Context diagram

```mermaid
flowchart LR
  U[Family member / cook<br/>browser] -->|HTTPS same-origin /api| P[Caddy reverse proxy<br/>static frontend + /api]
  P --> API[FastAPI API<br/>M2]
  API --> DDB[(DynamoDB<br/>andaaz-ENV)]
  API --> S3[(S3 private bucket)]
  API --> Q[[SQS jobs queue]]
  Q --> W[Worker runner<br/>M4]
  Q -. maxReceive=3 .-> DLQ[[SQS DLQ]]
  W --> PIPE[Pipeline stages<br/>M3]
  PIPE --> TR[Amazon Transcribe]
  PIPE --> BR[Amazon Bedrock<br/>Claude Opus 5.5 + Nova MME]
  PIPE --> S3
  W --> DDB
  U -->|presigned PUT/GET| S3
```

## 3. Component responsibilities

| Component | Owner | Responsibilities | Does not do |
|---|---|---|---|
| Frontend (React/Vite/TS) | M1 | Upload with consent, preview, polling timeline, review studio, evidence drawer, clarifications, editing, versions, cook mode, print/PDF, JSON/MD export download | Hold secrets, call AWS except presigned URLs, compute recipe logic |
| API (FastAPI) | M2 | Sessions/owner token, job CRUD, presigned upload, media validation (HEAD + ffprobe), enqueue once, recipe retrieval, answers/edits → new version, export, deletion, rate limiting, error envelope | Run pipeline stages or long-running work |
| Contracts | M2 | Pydantic models, state machine, errors, OpenAPI export | Business logic |
| Repository layer | M2 | All DynamoDB access (jobs, recipes, owners) | S3 artifact content |
| Worker runner | M4 | SQS consume, lease claim, heartbeat, stage sequencing, checkpoint skip, retries/backoff, DLQ, cancellation, cleanup | Model prompts or recipe logic |
| Pipeline stages | M3 | Normalize, transcribe, frames, speech normalization, vision, embeddings, alignment, synthesis, validation, clarifications | Change job status directly |
| AWS adapters | M4 | boto3 client factory (timeouts, retry mode), S3 and SQS adapters | DynamoDB queries (M2) |
| Infra | M4 | Terraform (bucket, queue+DLQ, table+GSI, IAM, budget), Compose, Caddy, CI | Application code |
| Eval harness | M3 | Offline metrics, judges, reports, A/B configs | Runtime path |

## 4. Processing pipeline

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant A as API
  participant S as S3
  participant D as DynamoDB
  participant Q as SQS
  participant W as Worker
  participant T as Transcribe
  participant M as Bedrock
  B->>A: POST /sessions (once) → HttpOnly cookie
  B->>A: POST /jobs {consent, filename, type, size}
  A->>D: put Job CREATED (owner_hash)
  A-->>B: {job, uploadUrl (PUT 10 min), objectKey}
  B->>S: PUT original video (presigned)
  B->>A: POST /jobs/{id}/start
  A->>S: HeadObject (size, exists)
  A->>A: ffprobe via presigned GET (codec, duration)
  A->>D: CREATED→UPLOADED→QUEUED (conditional)
  A->>Q: SendMessage {jobId, attempt}
  A-->>B: 202 Job QUEUED
  loop poll every ~2s while active
    B->>A: GET /jobs/{id}
  end
  Q->>W: ReceiveMessage
  W->>D: claim (QUEUED→TRANSCRIBING, lease)
  W->>S: normalize → normalized.mp4, audio.flac
  par Transcribe
    W->>T: StartTranscriptionJob (hi-IN+en-IN, custom vocabulary)
    W->>T: poll GetTranscriptionJob
  and Coarse frames
    W->>W: ffmpeg 1/2s + scene + motion candidates
  end
  W->>D: →EXTRACTING
  W->>W: dense frames ±3s around utterances; blur/dup filter
  W->>D: →ANALYZING
  W->>M: speech normalize + translate (1 call)
  W->>M: vision per window (≤8 frames, ≤MAX_VISION_CALLS_PER_JOB)
  W->>M: embeddings (Nova MME) for alignment
  W->>W: align (temporal + semantic + cross-modal + lexicon)
  W->>M: recipe synthesis (structured, cites evidence IDs)
  W->>D: →VALIDATING
  W->>W: deterministic validator + blind verifier (M) + clarifications
  W->>D: put Recipe v1; →NEEDS_REVIEW or READY
  B->>A: GET /jobs/{id}/recipe → recipe + evidence
  B->>A: PATCH /jobs/{id}/answers {expectedVersion, answers}
  A->>D: TransactWrite v2 (conditional)
  B->>A: GET /jobs/{id}/export?format=md
```

## 5. Job state machine

Canonical definition: [INTEGRATION_CONTRACT.md §4](INTEGRATION_CONTRACT.md#4-job-state-machine).

```mermaid
stateDiagram-v2
  [*] --> CREATED
  CREATED --> UPLOADED: start (upload valid)
  UPLOADED --> QUEUED: enqueued once
  QUEUED --> TRANSCRIBING: worker claim
  TRANSCRIBING --> EXTRACTING
  EXTRACTING --> ANALYZING
  ANALYZING --> VALIDATING
  VALIDATING --> NEEDS_REVIEW: open blocking clarifications
  VALIDATING --> READY: none blocking
  NEEDS_REVIEW --> READY: resolved / finalize
  CREATED --> FAILED
  UPLOADED --> FAILED
  QUEUED --> FAILED
  TRANSCRIBING --> FAILED
  EXTRACTING --> FAILED
  ANALYZING --> FAILED
  VALIDATING --> FAILED
  FAILED --> QUEUED: retry (retryable, attempts < MAX)
  CREATED --> CANCELLED
  QUEUED --> CANCELLED
  TRANSCRIBING --> CANCELLED
  NEEDS_REVIEW --> CANCELLED
  READY --> [*]
  CANCELLED --> [*]
```

## 6. AWS architecture (local demo)

| Resource | Config | Owner |
|---|---|---|
| S3 bucket `andaaz-${ENV}-${suffix}` | Block Public Access (all 4), SSE-S3, versioning off, CORS: `PUT,GET` from `APP_ORIGIN` only, lifecycle: abort incomplete multipart after 1 day, expire `jobs/` after `RETENTION_DAYS` as a backstop | M4 |
| SQS `andaaz-${ENV}-jobs` | Visibility 900 s (extended by heartbeat), receive wait 20 s, SSE-SQS, redrive to DLQ with maxReceiveCount 3 | M4 |
| SQS `andaaz-${ENV}-jobs-dlq` | Retention 14 days | M4 |
| DynamoDB `andaaz-${ENV}` | On-demand, PK/SK strings, GSI1 (owner), TTL attribute `ttl`, PITR on | M4 (infra), M2 (schema) |
| Transcribe | Batch jobs, output to `jobs/{id}/transcribe/` in the same bucket; custom vocabulary `andaaz-cooking-hi` | M3 (usage), M4 (IAM) |
| Bedrock | Model access enabled for Claude Opus 5.5, Nova Multimodal Embeddings, Cohere Embed v4 (eval), optional Fable 5.2 | M4 |
| IAM | `andaaz-api` and `andaaz-worker` policies (least privilege, see [SECURITY.md](SECURITY.md)); developers use an AWS profile that can assume them | M4 |
| AWS Budgets | Monthly budget with alerts at 50/80/100 % | M4 |

Region: **us-east-1** provisional (see [ENVIRONMENT.md](ENVIRONMENT.md)).

Local runtime: `docker compose up` starts `caddy` (static `frontend/dist` and the `/api` proxy, on `localhost:8080`), `api` (uvicorn), and `worker` (one or more replicas). Containers use the developer's AWS credentials, mounted read-only from `~/.aws` with `AWS_PROFILE`. Fixture mode needs no AWS.

## 7. Data flow and storage

| Data | Store | Written by | Read by | Deleted by |
|---|---|---|---|---|
| Original video | S3 `source/` | Browser (presigned) | Worker | DELETE / retention |
| Normalized media, audio | S3 `media/` | Worker | Transcribe, frames, browser playback | same |
| Frames | S3 `frames/` | Worker | Bedrock, browser (presigned) | same |
| Pipeline artifacts | S3 `artifacts/` | Worker | Worker, API (evidence for UI) | same |
| Job metadata, recipe versions, owners | DynamoDB | API, worker (via M2 repository) | API, worker | DELETE / TTL |
| Exports | S3 `exports/` | API | Browser (download) | same |
| Logs | stdout (JSON) | All | Developer | n/a; **no content** |

## 8. Failure handling

| Failure | Detection | Behaviour |
|---|---|---|
| Invalid / oversized / unsupported upload | API at `start` | 4xx error code, job stays CREATED; the user can re-upload with a new job |
| Upload never arrives | `start` → HeadObject 404 | `upload_missing` (409, retryable). After TTL: `upload_expired` |
| Duplicate `start` | Conditional update fails | Return the current job (200). No second message |
| Duplicate SQS delivery | `claim` finds an active lease | Ack and drop |
| Worker crash mid-stage | Lease expires; SQS redelivers | Reclaim, skip `done` stages (artifacts exist), resume |
| Transcribe FAILED | Poll status | `FAILED`, `transcription_failed`, retryable |
| Bedrock throttling | `ThrottlingException` | Adaptive retry (botocore, max 3) + stage-level backoff with jitter (2 more attempts), then `FAILED model_throttled` retryable |
| Model output invalid (schema) | Pydantic | One repair attempt that includes the validation errors, then fail the stage (`processing_failed`, retryable) |
| Unsupported claims | Validator / verifier | Downgrade or remove, or create a clarification. Never fail the job for this |
| Model budget exceeded | `CallBudget` | Stop extra calls. Missing windows become `unknown` plus a clarification. Recorded in `metrics.json` |
| Cancel | `cancelled()` check at stage boundaries | Stop, mark CANCELLED, delete derived artifacts (originals kept until DELETE) |
| Poison message | maxReceiveCount 3 | Goes to the DLQ. `scripts/dlq_inspect.py` lists it; job marked FAILED by the runner on its 3rd attempt |
| Version conflict | Conditional TransactWrite | 409 `version_conflict`; UI reloads and reapplies local edits |
| AccessDenied / bad credentials | botocore error | FAILED, `retryable=false`, operator-facing log line (no secrets) |

## 9. Concurrency model

- **API:** uvicorn with N workers. The API itself is stateless, and the in-memory rate limiter is per process, which is acceptable for a local demo (documented as Hardening → DynamoDB counters).
- **Worker:** one process handles one job at a time. Inside a job, `transcribe ∥ frames_coarse` run in a thread pool of 2, and vision windows run with `VISION_CONCURRENCY` (default 3) under the `CallBudget`. Scaling means running more Compose worker replicas; the lease makes this safe.
- **Ordering:** jobs are independent, and SQS standard queue order is not relied on.

## 10. Non-goals for the MVP

Kubernetes, multi-region, WebSockets/SSE, server-side PDF rendering, Cognito accounts, CDN/cloud hosting, and model fine-tuning on user videos. Each is classified in [IMPLEMENTATION_PLAN.md §5](IMPLEMENTATION_PLAN.md#5-system-design-concept-classification-part-8).
