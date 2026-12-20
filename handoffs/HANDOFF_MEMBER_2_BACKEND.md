# HANDOFF — Member 2: Backend & Application Platform

| Field | Value |
|---|---|
| Member | M2 — Senior Backend Architect (schema owner) |
| GitHub handle | _assigned by project lead_ |
| Agent prompt | [prompts/AGENT_PROMPT_MEMBER_2_BACKEND.md](../prompts/AGENT_PROMPT_MEMBER_2_BACKEND.md) |
| Contract version | INTEGRATION_CONTRACT 1.0.0 |
| Last updated | 2026-12-18 |

## A. Project introduction

ANDAAZ SE turns a short, consented Hindi/Hinglish cooking video into an editable, evidence-backed recipe. It never converts ambiguous gestures into exact measurements. Every quantity is `observed`, `estimated`, `confirmed` or `unknown`.

**Flow:**
1. The browser asks the API for a job and a presigned upload.
2. It uploads to S3 and calls start.
3. The API validates the upload and enqueues it once to SQS.
4. The worker (M4) runs the pipeline (M3) and writes Recipe v1 through **your repository**.
5. The UI fetches the recipe and evidence, submits answers and edits (which create **versions**), exports, and deletes.

**Your responsibility:** the API, the shared contract models that all members import, job lifecycle integrity, owner authorization, DynamoDB persistence, versioning, export and deletion.

## B. Repository setup

- **Repository:** `https://github.com/Swizknife/Winter-hack`.
- **Software:** Python 3.12, uv, FFmpeg/ffprobe ≥ 6, Git, gh. You need Docker and AWS CLI v2 only for real-AWS runs.
- **Setup:**
```bash
git clone https://github.com/Swizknife/Winter-hack.git && cd Winter-hack
git switch develop && git pull --ff-only
uv sync                                   # installs backend + dev deps from root pyproject (M4 creates it at G0)
cp .env.example .env                      # QUEUE_MODE=local PIPELINE_MODE=fixture for offline dev
uv run pytest backend/tests -q            # moto-based; no AWS needed
uv run uvicorn backend.app.main:create_app --factory --reload --port 8000
```
- **Branch:** create `feature/backend-<topic>` from `develop`. Contract work goes on `contract/<topic>`.

## C. Module ownership

| Category | Paths |
|---|---|
| Owns | `backend/app/main.py`, `backend/app/{api,services,repositories,auth,export,contracts}/**`, `backend/scripts/export_openapi.py`, `contracts/openapi.json`, `backend/tests/{api,services,repositories,contracts}/**`, `docs/API.md`, `docs/DATABASE.md` |
| May read | Everything |
| Must not modify | `backend/app/{pipeline,workers,adapters,core}/**`, `backend/eval/**`, `contracts/fixtures/**`, `frontend/**`, `infra/**`, CI, Docker, `scripts/**` |
| Shared, requires approval | `backend/app/contracts/**` and `docs/INTEGRATION_CONTRACT.md` (contract process; you are the schema owner), `CHANGELOG.md`, your playbook row |

## D. Technical specification

- **Technologies:** FastAPI, Pydantic v2 (strict), boto3 (through M4's client factory), python-ulid, ffprobe. Tests use pytest, moto and hypothesis.
- **Architecture:**
```
backend/app/
  main.py                      # create_app(): routers under /api/v1, /healthz, /readyz, middleware, handlers
  contracts/{enums,models,errors,state_machine,ports}.py
  api/{deps.py, errors.py, middleware.py, routers/{sessions,jobs,recipes,export,health}.py}
  auth/owner.py
  services/{jobs.py, media_validation.py, recipes.py, answers.py, rate_limit.py, deletion.py}
  repositories/{jobs.py, owners.py, keys.py}
  export/{json_export.py, markdown_export.py}
backend/scripts/export_openapi.py
```
- **Boundaries:**
  - Routers call services, and services call the repository and ports.
  - Only `repositories/` touches DynamoDB.
  - S3 and SQS go through M4's `ObjectStore` and `JobQueue`.
- **API produced:** [API.md](../docs/API.md) (all endpoints).
- **Database:** [DATABASE.md](../docs/DATABASE.md) (table, items, access patterns A1–A16).
- **Shared schemas:** you implement all of [INTEGRATION_CONTRACT.md §3–§8](../docs/INTEGRATION_CONTRACT.md).
- **Seams:**

| Seam | Direction |
|---|---|
| OpenAPI | You produce → M1 |
| `JobRepository` | You produce → M4 worker, M3 `run_validate` |
| `ObjectStore`, `JobQueue`, `Settings`, logger | M4 produces → you |
| Fixtures | M3 produces → your tests |

## E. Environment configuration

- **Variables** (names only; all read via M4's `Settings`): `ENV`, `AWS_REGION`, `AWS_PROFILE`, `RECIPE_BUCKET`, `JOBS_TABLE`, `JOBS_QUEUE_URL`, `QUEUE_MODE`, `PIPELINE_MODE`, `MAX_UPLOAD_MB`, `MIN_DURATION_S`, `MAX_DURATION_S`, `MAX_ATTEMPTS`, `RATE_LIMIT_JOBS_PER_HOUR`, `MAX_ACTIVE_JOBS_PER_OWNER`, `RETENTION_DAYS`, `PRESIGN_TTL_S`, `APP_ORIGIN`, `COOKIE_SECURE`, `LOG_LEVEL`.
- **Credentials:**
  - Run `aws configure sso` using the profile M4 provides (role `andaaz-api`).
  - Verify with `aws sts get-caller-identity --profile andaaz-dev`.
  - Never put keys in `.env`.

## F. Development milestones

### M2.1 — Contract package (G0, highest priority, on `contract/initial-models`)
- **Objective:** the shared models everyone imports.
- **Tasks:**
  - `enums.py`, `models.py` (including the `Quantity` invariant validator), `errors.py` (`ErrorCode`, `ApiError`), `state_machine.py` (`ALLOWED`, `can_transition`, `TERMINAL`, `ACTIVE`), and `ports.py` (Protocols, `StageContext`, `StageResult`).
  - `export_openapi.py`.
  - `test_fixtures_valid.py`.
- **Dependencies:** M3 fixtures (drafted in parallel; iterate together).
- **Expected files:** `backend/app/contracts/*.py`, `backend/scripts/export_openapi.py`, `contracts/openapi.json`, `backend/tests/contracts/*`.
- **Tests:**
  - The Quantity table tests cover all four statuses plus the invalid combinations.
  - The state machine property test covers every pair of states.
  - Every fixture validates.
  - Model round trips (camelCase alias → model → JSON).
- **Completion criteria:** the PR is approved by M1, M3 and M4; INTEGRATION_CONTRACT §12 is signed; CI is green.

### M2.2 — App skeleton and cross-cutting (Phase 1)
- **Objective:** an app shell with consistent errors and safety checks.
- **Tasks:**
  - `create_app`.
  - Request-ID middleware.
  - Error handlers (`ApiError`, validation, `ClientError` mapping, catch-all).
  - Origin check.
  - Body-size limit.
  - `/healthz`.
- **Dependencies:** M4 `Settings` and logger (use local stubs only if M4 has not merged them yet, and remove the stubs afterwards).
- **Expected files:** `main.py`, `api/{errors,middleware,deps}.py`, `routers/health.py`.
- **Tests:**
  - An unknown exception returns a 500 envelope with no stack trace.
  - A bad Origin on POST returns 403.
  - An oversized body returns 400.
- **Completion criteria:** the app starts, and `/healthz` returns 200.

### M2.3 — Owner sessions and auth (Phase 1)
- **Objective:** anonymous owner sessions and per-owner access control.
- **Tasks:**
  - `POST /sessions`.
  - Cookie flags.
  - Hashing.
  - The `get_owner_hash` dependency.
  - `load_owned_job` (job-ID regex check; returns 404 for jobs the caller does not own).
  - Owner repository (A14).
  - Session rate limit per IP.
- **Tests:**
  - Cookie attributes.
  - No-cookie returns 401.
  - The token is never stored raw.
  - Another owner's job returns 404.
- **Completion criteria:** the auth tests are green.

### M2.4 — Job repository (Phase 1 → Phase 2)
- **Objective:** all DynamoDB access for jobs in one place.
- **Tasks:**
  - A1–A9 in Phase 1.
  - A10–A16 in Phase 2.
  - Key helpers.
  - Cursor encoding.
  - A moto `create_table` fixture that matches M4's Terraform exactly.
- **Tests:**
  - A conditional transition fails on the wrong expected status.
  - Claim, lease and renew semantics (A6/A7).
  - TransactWrite version conflict.
  - List pagination.
  - Delete removes every item.
- **Completion criteria:** repository coverage ≥ 85 %.

### M2.5 — Jobs API (Phase 1)
- **Objective:** create, start and list jobs.
- **Tasks:**
  - `POST /jobs` (consent, limits, sanitization, rate and active-job caps, presign, `uploadHeaders`).
  - `POST /start` (idempotent; HeadObject; ffprobe via presigned GET with a 10 s timeout; codec allow-list; duration limits; transitions; enqueue once with revert on failure).
  - `GET /jobs`.
  - `GET /jobs/{id}`.
- **Dependencies:** M4 `ObjectStore` and `JobQueue` (use moto plus the local queue).
- **Tests:**
  - Every error code for these routes.
  - **Concurrent duplicate start sends exactly one SQS message.**
  - A lying-size upload is deleted.
  - Fake-video and codec cases (generate media with ffmpeg in tests).
- **Completion criteria:** at G1, a browser upload against real S3 reaches QUEUED with one message.

### M2.6 — Lifecycle endpoints (Phase 2)
- **Objective:** media, retry, cancel and readiness.
- **Tasks:**
  - `GET /media` (presigned GETs; only the frames referenced by the recipe).
  - `POST /retry`.
  - `POST /cancel`.
  - `/readyz`.
- **Tests:**
  - Retry only when FAILED and retryable with attempts below the maximum.
  - Cancel is rejected from terminal states.
  - readyz reports failures.
- **Completion criteria:** G2 fixture flow passes through these routes.

### M2.7 — Recipes, answers, versioning (Phase 3)
- **Objective:** apply user corrections safely and keep every version.
- **Tasks:**
  - `GET /recipe` (with filtered evidence from `evidence_bundle.json`).
  - `GET /recipe/versions`.
  - `PATCH /answers` (all six answer choices and seven edit ops; reference consistency; invariants; a user can never set observed; TransactWrite; finalize → READY).
- **Tests:**
  - `answers_c01_tbsp.json` applied to `recipe_v1.json` gives `recipe_v2.json` semantically (ignoring timestamps).
  - Stale version returns 409 with `currentVersion`.
  - `remove_ingredient` updates the steps.
  - Concurrency: two simultaneous PATCH requests produce one success and one 409.
- **Completion criteria:** version tests are green, and M1 can switch to the real API (G4).

### M2.8 — Export and deletion (Phase 3)
- **Objective:** export recipes and delete everything a user owns.
- **Tasks:**
  - JSON and Markdown exporters (status labels, time links, original text, provenance legend).
  - Stream the file with Content-Disposition and store it in `exports/`.
  - `DELETE` with full cleanup, including the Transcribe job.
- **Tests:**
  - Markdown snapshot.
  - JSON validates.
  - `test_delete_removes_everything` (moto).
  - Export failure returns `export_failed`.
- **Completion criteria:** export and delete tests are green.

### M2.9 — Hardening (Phase 5)
- **Objective:** close the remaining security and performance gaps.
- **Tasks:**
  - Rate-limit tests.
  - Ownership test parametrized over **every** route.
  - Fuzz invalid bodies.
  - Concurrency tests.
  - p95 check for `GET /jobs/{id}`.
  - Review against SECURITY.md rows 3, 5–11, 14, 17–19, 24.
- **Completion criteria:** your SECURITY rows are verified with test evidence.

## G. Testing instructions

```bash
uv run pytest backend/tests/{contracts,api,services,repositories} -q --cov=backend/app --cov-report=term-missing
#   expect: all pass; coverage ≥ 80% on contracts/services/repositories
uv run ruff check backend && uv run ruff format --check backend      # expect: clean
uv run mypy backend/app                                              # expect: Success
uv run python -m backend.scripts.export_openapi > contracts/openapi.json && git diff --exit-code contracts/openapi.json   # expect: no diff
```

## H. Git workflow

- **Branches:**
  - `contract/initial-models` (G0)
  - then `feature/backend-app-skeleton`, `-auth`, `-repository`, `-jobs-api`, `-lifecycle`, `-versioning`, `-export-delete`, `-hardening`
- **Commits:** `feat(backend): conditional CREATED→UPLOADED transition for idempotent start`.
- **PRs:** use the template. Paste the test output. State the contract impact and regenerate OpenAPI.
- **Shared files:**
  - Contract changes go only through `contract/*` with approvals.
  - Never edit fixtures; ask M3.
- **Conflicts:** rebase, then regenerate `openapi.json`. Never hand-merge it.

## I. Integration instructions

- **With M1:**
  - Publish `contracts/openapi.json` on every API change and announce it in the playbook.
  - Support the switch to the real API at G4.
  - Error codes must match API.md §4.
- **With M3:**
  - `run_validate` writes v1 through `put_recipe_version(recipe, expected_current=None)`.
  - Clarification options carry complete confirmed `Quantity` values, so your answer service can apply them directly.
  - Recipe evidence is read from `jobs/{id}/artifacts/evidence_bundle.json`.
- **With M4:**
  - The worker uses `claim`, `renew_lease`, `transition`, `set_stage`, `increment_attempts` and `get`.
  - Keep the moto table fixture equal to Terraform.
  - Consume `Settings`, `ObjectStore`, `JobQueue` and the logger.
  - `APP_ORIGIN` must match Caddy's origin.
- **Rehearsal checks:**
  - API flow with fixtures through the worker (G2).
  - Real AWS (G3).
  - Duplicate start, ownership, conflict, delete.

## J. Completion report (filled at hand-over, 2026-12-20)

| Item | Report |
|---|---|
| Features implemented | M2.1 contract package (merged at G0, PR #7). M2.2 app factory, error envelope, request-id / origin / body-limit middleware, `/healthz`, `/readyz` (PR #24). M2.3 owner sessions and access control (PR #28). M2.4 DynamoDB `JobRepository` A1–A16 (PR #25). M2.5 jobs API (PR #31). M2.6 media, retry, cancel (PR #33). M2.7 recipes, answers, versions. M2.8 export and delete. M2.9 per-owner rate limit, ownership test over every route, junk-body tests, p95 check, OpenAPI export. |
| Files created | `backend/app/main.py`; `api/{deps,errors,middleware}.py`; `api/routers/{health,sessions,jobs,recipes}.py`; `auth/owner.py`; `repositories/{keys,jobs,owners,health}.py`; `services/{rate_limit,media_validation,jobs,evidence,recipe_invariants,answers,recipes,deletion}.py`; `export/{json_export,markdown_export}.py`; `backend/scripts/export_openapi.py`; `contracts/openapi.json` (generated); tests under `backend/tests/{api,services,repositories,contracts}/`. |
| Files modified | `docs/API.md` (restored + §6 implementation notes), `docs/DATABASE.md` (A15 + §5a notes), `CHANGELOG.md` (C-8), `backend/m2-work.md`, this handoff. |
| APIs implemented | All of API.md §2: `POST /sessions`; `POST/GET /jobs`; `GET/DELETE /jobs/{id}`; `POST /jobs/{id}/start`, `/retry`, `/cancel`; `GET /jobs/{id}/media`, `/recipe`, `/recipe/versions`, `/export`; `PATCH /jobs/{id}/answers`; `/healthz`, `/readyz`. |
| APIs consumed | M4: `Settings`, logger, boto client factory, `ObjectStore` (S3), `JobQueue` (SQS / local). M3: `pipeline/keys.py` (S3 keys), `pipeline/speech/transcribe.job_name`, the evidence bundle and fixtures. |
| Schemas used | Every model in `backend/app/contracts/` (INTEGRATION_CONTRACT §3–§8). API-only: `SessionResponse`, `RecipeVersionList`, `AnswersResponse`. |
| Tests executed (commands) | `uv run pytest -q -m "not aws"`; `uv run ruff check backend scripts`; `uv run mypy`; `uv run python scripts/security_guards.py`; `python scripts/check_ownership.py --base origin/develop --branch <branch>`; `uv run python -m backend.scripts.export_openapi > contracts/openapi.json && git diff --exit-code contracts/openapi.json`. |
| Test results (summary) | Non-pipeline suite on `feature/backend-hardening`: **493 passed** (moto), ruff clean, mypy clean (140 files), security guards 0 FAIL, ownership OK. M2 coverage ≥ 90 % (repositories 91–97 %, services 85–97 %, routers 96–100 %). Golden fixture: `answers_c01_tbsp.json` on `recipe_v1.json` gives `recipe_v2.json` (ignoring timestamps). Real ffprobe tests pass with FFmpeg 9.1 (they skip when ffprobe is absent, as on the CI runner). |
| Environment requirements | Python 3.12, uv, FFmpeg/ffprobe ≥ 6 for `POST /start`. Settings as in §E. Nothing new requested from M4. |
| Known bugs / limits | (1) moto is not atomic across threads, so "two simultaneous requests, one wins" is tested deterministically; verify on real DynamoDB at G3. (2) Rate limits are per uvicorn worker (Docker runs 2). (3) A worker mid-stage may write an S3 object after DELETE finished; the S3 lifecycle rule and `purge_expired.py` are the backstop. |
| Outstanding work | Contract proposals O16 (user clarification without evidence), O17 (reorder vs invariant 3), O18 (`QUEUED→UPLOADED` in `ALLOWED`), O19 (`contentType` 400 vs 422) — see CHANGELOG C-8. G3 run against real AWS. |
| Integration instructions | **M1:** `cd frontend && npm run gen:api` after `contracts/openapi.json` lands, commit `src/api/generated/`; call `POST /api/v1/sessions` on load and once more after any 401; error codes as API.md §4 plus §6 notes. **M4:** the worker uses `backend.app.repositories.jobs.make_job_repository(settings)`; the moto table equals `dynamodb.tf`; please review C-8. **M3:** `run_validate` writes v1 with `put_recipe_version(recipe, expected_current=None)`; the API reads `artifacts/evidence_bundle.json` and deletes Transcribe jobs by your `job_name()`. |
| Git branches | `feature/backend-versioning` (M2.7), `feature/backend-export-delete` (M2.8), `contract/openapi` (generated `openapi.json`), `feature/backend-hardening` (M2.9). Merge in that order. |
| Commit hash | See each PR (the branch heads move with merges from `develop`). |
