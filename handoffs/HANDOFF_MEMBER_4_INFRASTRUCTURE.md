# HANDOFF — Member 4: AWS, Infrastructure, Workers & Integration

| Field | Value |
|---|---|
| Member | M4 — Cloud Solutions Architect, DevOps & Integration Lead |
| GitHub handle | _assigned by project lead_ |
| Agent prompt | [prompts/AGENT_PROMPT_MEMBER_4_INFRASTRUCTURE.md](../prompts/AGENT_PROMPT_MEMBER_4_INFRASTRUCTURE.md) |
| Contract version | INTEGRATION_CONTRACT 1.0.0 |
| Last updated | 2026-12-18 |

## A. Project introduction

ANDAAZ SE turns a short, consented Hindi or Hinglish cooking video into an editable, evidence-backed recipe. It never converts an ambiguous gesture into an exact measurement.

**Flow:**
1. Browser → Caddy (you) → FastAPI (M2) → DynamoDB, S3 and SQS (you provision these).
2. The worker (you) claims each job with a lease.
3. The worker runs M3's stages, which call Transcribe and Bedrock, and checkpoints every stage.
4. Each run ends with Recipe v1 (NEEDS_REVIEW or READY).
5. The user reviews and answers clarifications, and versions are created.

**Your responsibility:**
- A secure, least-privilege, reproducible platform.
- The reliable worker.
- CI and the ownership guardrails.
- Shared settings and logging.
- **Final integration of all four modules.** You are the only member who merges `develop` → `main`, and you produce the final verdict.

## B. Repository setup

- **Repository:** `https://github.com/Swizknife/Winter-hack`. **It was verified empty on 2026-12-18**, so you create the first commit (see [IMPLEMENTATION_PLAN §6.2](../docs/IMPLEMENTATION_PLAN.md)).
- **Software:** Git, gh, Docker ≥ 24 and Compose ≥ 2.20, Terraform ≥ 1.7, AWS CLI v2, Python 3.12 + uv, Node 22, gitleaks. tflint is optional.
- **First steps:**
```bash
git ls-remote --heads https://github.com/Swizknife/Winter-hack.git   # expect: no output (empty). If not empty: STOP and audit.
git clone https://github.com/Swizknife/Winter-hack.git && cd Winter-hack
# add skeleton, .gitignore, .env.example, CODEOWNERS, CI, pyproject (M4.1), then:
git switch -c main && git add -A && git commit -m "chore: initial repository skeleton and planning docs"
git push -u origin main && git switch -c develop && git push -u origin develop
```
- **Branch:** create `feature/infrastructure-<topic>` from `develop`.

## C. Module ownership

| Category | Paths |
|---|---|
| Owns | `backend/app/{workers,adapters,core}/**`, `backend/tests/{workers,adapters,core}/**`, `infra/**`, `docker-compose*.yml`, `backend/Dockerfile`, `Caddyfile`, `.github/**`, `scripts/**` (except `build_vocabulary.py`), `e2e/` harness (config, compose wiring, system and failure specs), `.env.example`, `.gitignore`, `CODEOWNERS`, root `pyproject.toml` and lockfiles; docs: ARCHITECTURE, IMPLEMENTATION_PLAN, ENVIRONMENT, TESTING, DEPLOYMENT, INTEGRATION_CONTRACT (process), SECURITY, COST_MODEL, REPOSITORY_AUDIT, `AGENTS.md`, `TEAM_INTEGRATION_PLAYBOOK.md` |
| May read | Everything |
| Must not modify | M1, M2 and M3 module code, contracts and fixtures (trivial merge-conflict resolution in append-only shared docs is the only exception) |
| Shared, requires approval | `CHANGELOG.md`, `docs/INTEGRATION_CONTRACT.md` schema content (M2), new environment variables requested by others |

## D. Technical specification

- **Technologies:** Terraform (AWS provider), boto3, pydantic-settings, Docker, Compose, Caddy 2, GitHub Actions, gitleaks, pip-audit, npm audit, Playwright, axe, moto.
- **AWS resources** ([DEPLOYMENT §2](../docs/DEPLOYMENT.md), [SECURITY §3](../docs/SECURITY.md)):
  - S3 bucket: private, SSE-S3, TLS-only, CORS restricted to `APP_ORIGIN`, lifecycle rules.
  - SQS jobs queue (visibility 900 s, wait 20 s) and DLQ (maxReceive 3).
  - DynamoDB `andaaz-${env}`: PK/SK, GSI1, TTL, PITR.
  - IAM roles `andaaz-api`, `andaaz-worker` and `andaaz-eval`.
  - AWS Budgets.
- **Architecture:**
```
backend/app/core/{settings.py, logging.py}
backend/app/adapters/{aws/{clients.py,s3.py,sqs.py}, local_queue.py}
backend/app/workers/{main.py, runner.py, heartbeat.py, cleanup.py}
infra/terraform/{main.tf, s3.tf, sqs.tf, dynamodb.tf, iam.tf, budgets.tf, variables.tf, outputs.tf, README.md}
scripts/{aws_smoke.py, dlq_inspect.py, purge_expired.py, empty_bucket.py, check_ownership.py, check_bundle_secrets.sh, README.md}
docker-compose.yml · docker-compose.fixture.yml · backend/Dockerfile · Caddyfile
.github/{workflows/ci.yml, pull_request_template.md} · CODEOWNERS
e2e/{playwright.config.ts, specs/system/*.spec.ts, specs/failures/*.spec.ts}
```
- **Interface dependencies:**
  - **Producer:** `Settings`, the logger, `ObjectStore`, `JobQueue` and the client factory (consumed by M2 and M3).
  - **Consumer:** `JobRepository`, the contracts and the state machine (from M2); `STAGES`, `StageError`, `CallBudget` and the fakes (from M3).
- **Shared schemas:** `Job`, `JobStatus`, `StageName`, `StageState`, `StageInfo`, `JobError`, `ErrorCode`, `ALLOWED`, `StageContext` and `StageResult`.
- **Queue message:** `{"jobId": "job_…", "attempt": 1}`.

## E. Environment configuration

- **You own every variable** in [ENVIRONMENT.md](../docs/ENVIRONMENT.md) and its typed `Settings` field.
- **Worker variables:** `QUEUE_MODE`, `PIPELINE_MODE`, `MAX_ATTEMPTS`, `LEASE_S`, `HEARTBEAT_S`, `LOG_LEVEL`, `RETENTION_DAYS`, `APP_ORIGIN`, `JOBS_QUEUE_URL`, `JOBS_DLQ_URL`, `RECIPE_BUCKET`, `JOBS_TABLE`, `AWS_REGION`, `AWS_PROFILE`.
- **Terraform variables:** `env`, `region`, `app_origin`, `budget_usd`, `alert_emails`, `retention_days`, `bedrock_model_arns`, `sso_principal_arns`.
- **Credentials:** AWS IAM Identity Center (SSO) profiles only (`aws configure sso`). No long-lived access keys. Compose mounts `~/.aws` read-only.
- **Verify:**
```bash
aws sts get-caller-identity --profile andaaz-dev
terraform -chdir=infra/terraform init && terraform -chdir=infra/terraform validate && terraform -chdir=infra/terraform plan -var-file=dev.tfvars
uv run python scripts/aws_smoke.py --profile andaaz-dev     # expect: every line PASS
```

## F. Development milestones

### M4.1 — Repository foundation (G0)
- **Objective:** a safe, structured, empty-but-wired repository.
- **Tasks:**
  - Re-verify that the repo is empty.
  - Create the skeleton per the ownership map.
  - Add `.gitignore`, `.env.example` (names only), `CODEOWNERS` (placeholder handles) and the PR template.
  - Add the root `pyproject.toml` (uv workspace, ruff, mypy, pytest markers) and `scripts/check_ownership.py`.
  - Add the CI skeleton (secrets, ownership, lint).
  - Commit the planning docs.
  - Push `main`, then create `develop`.
  - Check branch protection and rulesets, and record the result.
- **Expected files:** see §D tree (skeleton), plus all planning docs.
- **Tests:** `check_ownership.py` unit tests; gitleaks passes on the first commit.
- **Completion criteria:** `main` and `develop` exist, CI runs green on an empty PR, and the members can branch.

### M4.2 — Settings, logging, adapters (G0 → Phase 1)
- **Objective:** a single entry point for configuration and AWS access.
- **Tasks:**
  - Write `Settings` with every variable.
  - Add the fail-fast rules: missing model IDs in aws mode, and `EVAL_EMBEDDING_MODEL_ID` equal to `EMBEDDING_MODEL_ID`.
  - Add the JSON logger with redaction.
  - Add the client factory with timeouts and adaptive retries.
  - Implement S3 `ObjectStore`, and the SQS and local `JobQueue`.
- **Dependencies:** M2's `ports.py` Protocols (G0).
- **Expected files:** `backend/app/core/**`, `backend/app/adapters/**`, `backend/tests/{core,adapters}/**`.
- **Tests:**
  - The fail-fast cases.
  - Redaction removes the signature, credential, token, cookie and transcript fields.
  - Presigned PUT and GET.
  - `delete_prefix`.
  - Queue send and receive in moto.
- **Completion criteria:** M2 and M3 import these modules without stubs.

### M4.3 — AWS foundation and smoke (G1)
- **Objective:** real AWS resources, least privilege, verified access.
- **Tasks:**
  - Terraform for S3, SQS + DLQ, DynamoDB, IAM ×3 and Budgets.
  - `plan`, then `apply` to dev.
  - `aws_smoke.py`.
  - Confirm the region and model IDs (`list-inference-profiles`) and record them in CHANGELOG.
- **Expected files:** `infra/terraform/**`, `scripts/aws_smoke.py`, `infra/README.md`.
- **Tests:**
  - `terraform validate` and `fmt -check`.
  - The smoke test passes.
  - An **IAM negative test**: the api role cannot call Bedrock, and the worker role cannot read outside `jobs/*`.
- **Completion criteria:** G1 smoke evidence in the playbook.

### M4.4 — Worker runner (Phase 2, G2)
- **Objective:** reliable, idempotent job execution.
- **Tasks:**
  - Long-poll.
  - Claim with a lease, and a heartbeat that renews the lease and the message visibility.
  - Build the per-job workdir and `StageContext`.
  - Sequence the stages, with `transcribe ∥ frames_coarse`.
  - Retry stages with backoff.
  - Fail the job on the third receive.
  - Cancellation cleanup.
  - SIGTERM drain.
- **Dependencies:** M2's `JobRepository`; M3's `STAGES` and fakes (use stub stages until they are merged).
- **Expected files:** `backend/app/workers/**`, `backend/tests/workers/**`.
- **Tests:**
  - Duplicate delivery.
  - Expired-lease reclaim.
  - Crash after the vision artifact, then resume with no repeat vision call.
  - Throttling backoff.
  - Poison message goes to the DLQ.
  - Cancel cleanup keeps `source/`.
  - The workdir is removed.
- **Completion criteria:** the fixture job reaches NEEDS_REVIEW through the worker (G2).

### M4.5 — Containers and local demo (Phase 2)
- **Objective:** a one-command demo.
- **Tasks:**
  - Multi-stage `Dockerfile` (non-root, ffmpeg, `api` and `worker` targets).
  - `docker-compose.yml`: Caddy, api, worker, tmpfs and resource limits.
  - `docker-compose.fixture.yml`: moto sidecar plus fixture mode.
  - Caddyfile: SPA fallback, `/api` proxy, security headers and CSP.
- **Expected files:** `backend/Dockerfile`, `docker-compose*.yml`, `Caddyfile`.
- **Tests:**
  - Compose health checks.
  - `curl localhost:8080/healthz` returns 200.
  - Header check (CSP, `X-Content-Type-Options`, `Referrer-Policy`).
  - Fixture mode needs no AWS credentials.
- **Completion criteria:** `docker compose -f docker-compose.yml -f docker-compose.fixture.yml up` serves the app, and the fixture flow completes.

### M4.6 — CI pipeline (Phase 1 → Phase 5)
- **Objective:** automated quality gates.
- **Tasks:** CI jobs:
  - secrets
  - ownership
  - backend (lint, type, tests, coverage, OpenAPI drift)
  - frontend (lint, type, tests, TS drift, build, bundle scan)
  - eval-replay guardrails
  - e2e-fixture
  - audit

  Use caching.
- **Expected files:** `.github/workflows/ci.yml`.
- **Completion criteria:** all jobs run on every PR to `develop`, and a deliberately broken PR fails the right job.

### M4.7 — E2E harness and failure scenarios (Phase 4–5)
- **Objective:** deterministic system tests.
- **Tasks:**
  - Playwright config with Compose startup.
  - System specs and failure specs ([TESTING §4](../docs/TESTING.md)):
    - Bad uploads: invalid upload, oversized upload, unsupported codec.
    - Pipeline failures: Transcribe failure (fake), throttling (fake).
    - Job control: duplicate start, worker crash/resume, cancel, page refresh.
    - Access and data: version conflict, other owner returns 404, delete removes everything, export failure.
- **Expected files:** `e2e/**` (except `e2e/specs/ui/**`, which M1 owns).
- **Completion criteria:** the e2e-fixture CI job is green.

### M4.8 — Operations scripts (Phase 5)
- **Objective:** keep the platform observable and clean.
- **Tasks:**
  - `dlq_inspect.py` (with `--redrive`).
  - `purge_expired.py` (with `--dry-run`).
  - `empty_bucket.py`.
  - `check_bundle_secrets.sh`.
  - Budget alert verification.
- **Completion criteria:** each script is documented in `scripts/README.md` and exercised against dev.

### M4.9 — Security audit (Phase 5, G5)
- **Objective:** every risk verified with evidence.
- **Tasks:** go through every row of [SECURITY §2](../docs/SECURITY.md): run the test or check, and record the evidence. Also:
  - pip-audit and npm audit
  - an IAM negative test
  - a log sample review (no URLs or transcripts)
  - S3 public-access checks
- **Completion criteria:** all 25 rows are marked verified in the SECURITY evidence table.

### M4.10 — Final integration and verdict (Phase 6, G6)
- **Objective:** one working, verified application.
- **Tasks:**
  - Execute [TEAM_INTEGRATION_PLAYBOOK §6](../TEAM_INTEGRATION_PLAYBOOK.md) in order, running the tests after each merge.
  - Run the real-AWS gajar ka halwa test (22 steps) and every failure case.
  - Test mobile layouts at 360, 768 and 1440 px.
  - Complete the release checklist ([DEPLOYMENT §8](../docs/DEPLOYMENT.md)).
  - Tag `v1.0.0`.
  - Record the verdict.
- **Completion criteria:** the verdict is recorded with evidence for every acceptance item ([PLANNING_DELIVERABLE §12](../PLANNING_DELIVERABLE.md#deliverable-12--final-acceptance-checklist)).

## G. Testing instructions

```bash
uv run pytest backend/tests/{workers,adapters,core} -q --cov=backend/app --cov-report=term-missing   # expect: all pass
uv run python scripts/check_ownership.py --base origin/develop --branch "$(git branch --show-current)"  # expect: OK
gitleaks detect --no-banner                                                                          # expect: no leaks found
terraform -chdir=infra/terraform fmt -check && terraform -chdir=infra/terraform validate             # expect: Success
docker compose -f docker-compose.yml -f docker-compose.fixture.yml up -d --build
curl -fsS http://localhost:8080/healthz                                                              # expect: {"status":"ok"}
cd e2e && npx playwright test                                                                        # expect: all pass
uv run python scripts/aws_smoke.py --profile andaaz-dev                                              # expect: all PASS (real AWS)
```

## H. Git workflow

- **Branches:** `feature/infrastructure-skeleton`, `-settings-logging`, `-adapters`, `-terraform`, `-worker`, `-compose`, `-ci`, `-e2e`, `-ops-scripts`, `-security-audit`.
- **Commits:** `feat(infra): add lease heartbeat with SQS visibility extension`.
- **PRs:**
  - Your PRs are reviewed by another member.
  - Paste the test output, plus the `terraform plan` summary (no secrets) for infrastructure changes.
- **As integrator:**
  - Merge into `develop` only when CI is green **and** you have re-run the tests locally.
  - Merge `develop` → `main` only at gates (tags `g0` to `g6`, then `v1.0.0`).
  - Roll back with `git revert -m 1 <merge>`.
- **Never** force-push, rewrite shared history or overwrite existing branches.
- **Conflicts:** for append-only docs (CHANGELOG, playbook), keep both sides. Return code conflicts to the file owner.

## I. Integration instructions

- **With M2:**
  - The worker uses `JobRepository` (`claim`, `renew_lease`, `transition`, `set_stage`, `increment_attempts`, `get`).
  - The moto table fixture must equal Terraform; diff them at every gate.
  - `APP_ORIGIN` must match Caddy's origin and the S3 CORS rule.
  - Provide `Settings`, the logger and the adapters.
- **With M3:**
  - Import `STAGES` and run them in order. In fixture mode, wire in M3's fakes.
  - The IAM worker policy must include exactly the Bedrock model and inference-profile ARNs that M3 uses.
  - Provide the eval role and a budget for live eval.
- **With M1:**
  - Caddy serves `frontend/dist` with an SPA fallback.
  - The CSP allows `self`, `blob:` and `*.amazonaws.com` for media and images.
  - The E2E harness runs M1's UI specs.
- **Rehearsal checks:**

  | Gate | Check |
  |---|---|
  | G2 | Fixture flow in Compose |
  | G3 | Real-AWS flow |
  | G4 | UI against the real API |
  | G5 | Security audit |
  | G6 | Final runbook and verdict |

## J. Completion report (fill in at hand-over)

| Item | Report |
|---|---|
| Features implemented | |
| Files created | |
| Files modified | |
| APIs implemented / consumed | |
| Schemas used | |
| Tests executed (commands) | |
| Test results (paste summary output) | |
| Environment requirements | |
| Known bugs | |
| Outstanding work | |
| Integration instructions | |
| Git branch | |
| Commit hash | |
