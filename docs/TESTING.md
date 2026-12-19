# TESTING.md — Testing Strategy

| Field | Value |
|---|---|
| Owner | Member 4 (strategy, CI, E2E) |
| Module tests | Each member owns the tests for their module |
| Rule | **No test result is claimed without command output.** Never merge untested work because an agent says it is done |

---

## 1. Test pyramid and ownership

| Level | Tools | Owner | Runs |
|---|---|---|---|
| Unit (frontend) | Vitest, Testing Library | M1 | Every PR |
| Unit (backend contracts, services, repositories) | pytest, moto | M2 | Every PR |
| Unit (pipeline) | pytest, synthetic media generated with ffmpeg | M3 | Every PR |
| Unit (worker, adapters, settings, logging) | pytest, moto | M4 | Every PR |
| Contract | Fixture validation, OpenAPI drift, TS drift | M2 + M1, CI by M4 | Every PR |
| Integration (API + DDB + S3 + SQS) | FastAPI TestClient + moto | M2 | Every PR |
| Integration (worker + pipeline, fixture mode) | pytest + moto + fakes | M4 + M3 | Every PR |
| AI evaluation (replay) | `backend/eval` replay mode | M3, CI by M4 | Every pipeline PR |
| AI evaluation (live) | `backend/eval` live mode | M3 | Before each gate (budget-capped) |
| E2E (fixture) | Playwright + axe against Compose (`PIPELINE_MODE=fixture`, `QUEUE_MODE=local` or ElasticMQ-free in-process) | M4 (+M1 specs) | Every PR to `develop` |
| E2E (real AWS) | Playwright script + manual checklist | M4 with all | G3, G6 |
| Security | gitleaks, pip-audit, npm audit, ownership tests, bundle secret scan, log redaction | M4 | Every PR |
| Performance | Stage latency from `metrics.json`; API p95 under local load (`hey` or `locust`, 20 RPS on GET /jobs/{id}) | M4 | G5, G6 |
| Accessibility | axe in Playwright, manual keyboard/screen-reader pass | M1 | G4, G6 |

## 2. Commands (to be created exactly as named)

```bash
# Backend (from repo root)
uv sync                                   # or: python -m venv .venv && pip install -e "backend[dev]"
uv run pytest backend/tests -q            # all backend unit+integration (moto, fakes; no AWS)
uv run pytest backend/tests -m aws -q     # real AWS smoke (requires AWS_PROFILE); excluded by default
uv run ruff check backend && uv run ruff format --check backend
uv run mypy backend/app
uv run python -m backend.scripts.export_openapi > contracts/openapi.json && git diff --exit-code contracts/openapi.json

# Frontend
cd frontend && npm ci
npm run gen:api && git diff --exit-code src/api/generated
npm run lint && npm run typecheck && npm test -- --run
npm run build

# Eval
uv run python -m backend.eval.run_eval --config baseline --split dev --mode replay
uv run python -m backend.eval.run_eval --config baseline --split dev --mode live   # costs money

# E2E
docker compose -f docker-compose.yml -f docker-compose.fixture.yml up -d --build
cd e2e && npm ci && npx playwright test
docker compose down -v
```

## 3. Required test cases by module

### M1 Frontend
- Upload: rejects a wrong type, an oversized file and a duration outside the limits (using a mocked `<video>` metadata). Shows a preview. Consent is required. Shows real upload % via a mocked XHR progress.
- Processing: polling stops at a terminal state; the page resumes after a refresh (from the URL and localStorage); the failed state offers retry only when retryable.
- Review: a TimeChip seeks the video; answering `c-01` sends a correct `AnswersRequest` (fixture `answers_c01_tbsp.json`); a 409 conflict flow re-applies local edits; status labels show text and icon.
- Cook mode: keyboard navigation; the timer appears only when `statedDuration` is set.
- Every API error code maps to a message and an action.

### M2 Backend
- State machine: every allowed transition succeeds and every disallowed one fails (property test over all pairs).
- `POST /jobs`: consent false → 400; size → 413; type → 422; rate limit → 429.
- `start`: missing object → 409; lying size → 413 (object deleted); fake video → 422; duration limits; **duplicate start → one SQS message** (moto queue count = 1).
- Ownership: every route with another owner's cookie → 404.
- Answers: option, custom, keep_approximate, unknown, correct_text and confirm; reference consistency after remove_ingredient; stale version → 409; finalize → READY; quantity invariants enforced (a user cannot create `observed`).
- Export: the Markdown contains the status labels and time links; the JSON validates against the schema.
- DELETE removes every item and S3 object.
- Fixture files validate (`test_fixtures_valid.py`).

### M3 AI
Listed in [AI_PIPELINE.md §6](AI_PIPELINE.md#6-testing-m3). Key guarantees:
- **unsupported-exact rate = 0** on fixtures and replay eval,
- unknown IDs are rejected,
- original text is never mutated,
- frame PTS are correct on VFR input,
- the injection test passes,
- the budget is respected.

### M4 Worker and infrastructure
- Claim: a duplicate delivery with a live lease is dropped; an expired lease is reclaimed.
- Checkpoint: after a crash (an exception injected after the `vision` artifact is written), the retry does not call the vision fake again (call counter).
- Retry bounds: throttling → backoff → FAILED `model_throttled` retryable after the limits; a poison message ends in the DLQ after 3 receives.
- Cancel: the stage boundary stops processing; derived artifacts are deleted.
- Settings: fail-fast on missing model IDs in aws mode; eval embedder equal to runtime embedder → error.
- Logging: redaction of signed URLs, cookies and transcript fields.
- `readyz` reports failing dependencies.

## 4. End-to-end system test (Part 17): gajar ka halwa

**Preconditions:** a consented gajar ka halwa video (about 2–3 min, Hinglish, includes "thoda sa ghee" with a visible spoon). The full stack runs against real AWS (`PIPELINE_MODE=aws`).

| # | Step | Expected result | Evidence to capture |
|---|---|---|---|
| 1 | Select the video on `/new` | Client validation passes. Preview, duration and size are shown | Screenshot |
| 2 | Tick consent, click Generate | `POST /jobs` 201 with `status CREATED` | Network log (URL redacted) |
| 3 | n/a | Response includes a presigned PUT, TTL 600 s | n/a |
| 4 | Browser uploads | S3 PUT 200, real progress % | Screenshot |
| 5 | `POST /start` | HeadObject + ffprobe pass. Status QUEUED | API log line |
| 6 | n/a | SQS has exactly 1 message for the job | `aws sqs get-queue-attributes` |
| 7 | Worker | Claims with a lease. Status TRANSCRIBING | Worker log |
| 8 | n/a | `media/normalized.mp4`, `audio.flac` exist | `aws s3 ls` |
| 9 | n/a | Transcribe job COMPLETED (hi-IN/en-IN identified) | `aws transcribe get-transcription-job` |
| 10 | n/a | `artifacts/transcript.json` with utterances and word times | File check |
| 11 | n/a | Frames with true PTS. `frames.json` | File check |
| 12 | n/a | `observations.json` (Bedrock vision) | File check |
| 13 | n/a | `alignment.json`, `evidence_bundle.json`, including the visual-only milk pour if present | File check |
| 14 | n/a | `recipe_draft.json` structured | File check |
| 15 | n/a | `validation.json`: zero unknown IDs remain; no unsupported exact quantities | File check |
| 16 | n/a | Clarification "At 00:18 … spoonful of ghee …" exists. Status NEEDS_REVIEW | UI |
| 17 | Open the review studio | Video, transcript, ingredients (ghee "Estimated · One spoonful"), steps with time chips | Screenshot |
| 18 | Answer "Tablespoon" | `PATCH /answers` 200 | Network log |
| 19 | n/a | Version 2: ghee "Confirmed by you · 1 tbsp", parentVersion 1; status READY | UI + `GET /versions` |
| 20 | Open the final recipe | Statuses, checkpoints and time links render | Screenshot |
| 21 | Start cooking | One step per screen; checkpoint frame; "Watch at 00:35" plays the original segment | Screenshot |
| 22 | Export Markdown and JSON, then print to PDF | Files download; ghee shows "1 tbsp (confirmed by you)"; Devanagari intact in the PDF | Files attached |

### Failure-case tests (expected results)

| Case | How to trigger | Expected result |
|---|---|---|
| Invalid upload | Rename a `.txt` to `.mp4` | `start` → 422 `invalid_media`; job stays CREATED; UI offers another file |
| Oversized video | 120 MB file (or a lying `sizeBytes`) | `POST /jobs` 413, or `start` 413 with the object deleted |
| Unsupported codec | A video with ProRes or Theora | 422 `unsupported_codec` |
| Missing speech | A silent video, or no audio track | Pipeline completes. Steps are visual-only (`provenance: visual`). `missing_info` clarifications appear. No transcript-derived claims |
| Poor visual evidence | A dark or blurry video | Many windows flagged `no_visual_evidence`. Quantities are `unknown`/`estimated`. Clarifications appear. No fabricated observations |
| Transcription failure | Stub `FailureReason`, or invalid media injected for Transcribe | FAILED `transcription_failed`, retryable. Retry works |
| Bedrock throttling | Fake raises `ThrottlingException` N times | Backoff, then success; or FAILED `model_throttled` retryable after the limits |
| Duplicate job starts | Call `start` twice concurrently | One SQS message. Both responses return the same job |
| Worker failure | Kill the worker during `vision` | Lease expires, the message is redelivered, completed stages are skipped, the job finishes |
| Retry | `POST /retry` on a retryable FAILED job | QUEUED, attempt + 1, resumes from the checkpoint |
| Cancellation | `POST /cancel` during ANALYZING | CANCELLED at the next boundary. Derived artifacts deleted. Original kept until DELETE |
| Refresh during processing | Reload `/jobs/:id` | Polling resumes. No new job is created |
| Version conflicts | Two tabs answer with the same `expectedVersion` | The second gets 409 `version_conflict` and the UI re-applies its edits on the latest version |
| Unauthorized access | Another browser profile requests the job | 404 on every route |
| Deletion | `DELETE /jobs/{id}` | 204. Zero DynamoDB items and zero S3 objects under the prefix. Transcribe job deleted |
| Export failures | S3 put of the export fails (moto error injection) | 500 `export_failed` retryable. UI shows retry |

## 5. CI pipeline (`.github/workflows/ci.yml`, M4)

Jobs:
1. `secrets`: gitleaks.
2. `ownership`: `scripts/check_ownership.py` (paths changed vs branch prefix; contract paths only on `contract/*`).
3. `backend`: ruff, mypy, pytest (with coverage), OpenAPI drift check.
4. `frontend`: lint, typecheck, vitest, TS drift check, build, bundle secret scan.
5. `eval-replay`: guardrails (unsupported-exact = 0, citation validity = 100 %).
6. `e2e-fixture`: Compose + Playwright + axe (on PRs to `develop` and `main`).
7. `audit`: pip-audit, npm audit (high).

Required to merge: all of the above. If GitHub branch protection is unavailable on the plan, the integrator (M4) merges only PRs with a green CI run (see [TEAM_INTEGRATION_PLAYBOOK.md](../TEAM_INTEGRATION_PLAYBOOK.md)).

## 6. Test data

- `contracts/fixtures/gajar_ka_halwa/`: golden fixtures (M3).
- `backend/tests/media/`: tiny synthetic videos **generated at test time** with ffmpeg (`testsrc`, `sine`), including a variable-frame-rate sample. No binaries are committed except tiny fixture frames marked "FIXTURE".
- The eval set lives in private S3. It is never in git and never used in CI.
