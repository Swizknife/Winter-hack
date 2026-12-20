# M2 Work Log — Backend & Application Platform

Running record of what M2 did, how it was executed, what was verified, and what is open. Updated as work proceeds.
Every result below is from a command actually run; nothing is claimed that was not executed.

| Field | Value |
|---|---|
| Member | M2 (backend, schema owner) |
| Agent | Claude Code (Sonnet 5.5) working for the M2 owner |
| Started | 2026-12-18 |
| Current milestone | **M2.1** contract package and **M2.2** app skeleton done locally. Next: M2.4 repository (M4's worker is waiting on it) |
| Branches | `contract/initial-models` (rebased onto `origin/develop`) and `feature/backend-app-skeleton` (contract + M4 PR #1 + M2.2). Local only, not pushed (D8) |
| Contract version targeted | INTEGRATION_CONTRACT 1.0.0-draft (+ C-7 proposal) |

---

## 1. Decisions made by the owner (asked, not assumed)

| # | Question | Owner's answer |
|---|---|---|
| D1 | Where does code live while the folder is not a git repo and GitHub is empty? | Local `git init`, **no push**. Branch `contract/initial-models`. |
| D2 | Python / dependencies while M4's root `pyproject.toml` does not exist? | Temporary `backend/pyproject.toml`, to be replaced by M4's. |
| D3 | M3's fixtures do not exist yet. | Build contracts now; the fixture test skips until M3 delivers; sign-off marked pending. |
| D4 | Where does this log live? | `backend/m2-work.md`. |
| D5 | Contract says `strict=True`, which breaks dict validation of enums. | **Drop model-level `strict=True`** (logged as CHANGELOG C-7). |
| D6 | How to treat contract types that are used but defined nowhere (O1-O3)? | Keep them checked in, **find the documented owner and tell them** (see §7a). |
| D7 | M2.2+ needs M4's Settings, logger and adapters. | **Wait for M4.** No stand-ins, no work outside M2.1 until they exist. |
| D8 | Push the contract branch for review? | **No, keep local.** |

## 1a. M4's reply (2026-12-19) and what M4 now needs from M2

M4 pushed PR #1 (`feature/infrastructure-settings-logging` into `develop`). Answers to my §7a questions:

- **QueueMessage:** `backend.app.adapters.queue.QueueMessage(job_id, attempt, receipt_handle, receive_count)`. Wire body `{"jobId","attempt"}`. M2 only calls `queue.enqueue(job_id, attempt)`.
- **Settings / logger:** `backend.app.core.settings.{Settings, get_settings, QueueMode, PipelineMode}`; `backend.app.core.logging.{configure_logging, get_logger, JobLogger}`.
- **Adapters:** `adapters.factory.{make_object_store, make_job_queue}`, `adapters.aws.clients.client`, `S3ObjectStore`, `SqsJobQueue`, `LocalJobQueue`.

M4 is waiting on M2 for:

| M4 asks | Status |
|---|---|
| `contracts/`: JobStatus, StageName, ErrorCode, Job, JobError, StageInfo, InvalidStateTransition | **Done** (M2.1), local only |
| `repositories/jobs.py` with `make_job_repository(settings)`: `get`, `claim`, `renew_lease`, `transition`, `set_stage`, `delete_job` | **Not started** (M2.4). All six are already in the contract's `JobRepository` Protocol (§8.1), including `delete_job` (see O12) |
| `main.py` exposing `/healthz` and `/readyz` (Docker runs `backend.app.main:app`) | **Done** (M2.2) |
| Ask M4 to add fastapi + uvicorn to `pyproject.toml` (M4 owns it) | **Open** (see O10) |
| Optional `backend/scripts/export_openapi.py` | Not started |

## 2. Repository state found (verified)

- `c:\VSC\work\winter-hack` was **not a git repo**; it contained only the planning docs.
- `git ls-remote --heads https://github.com/Swizknife/Winter-hack.git` returned nothing: **remote still empty**, no `develop`.
- `gh auth status`: logged in as `Swizknife`.
- No `pyproject.toml`, no `backend/`, no `contracts/`, no M4 skeleton, no M3 fixtures.
- Tools present: uv 0.12.23, ffmpeg/ffprobe 9.1, git 2.50.1. System Python is 3.13.4; `uv sync` selected Python **3.12.15**, matching the plan.

## 3. Execution log

1. Read `AGENTS.md`, `prompts/AGENT_PROMPT_MEMBER_2_BACKEND.md` and `docs/INTEGRATION_CONTRACT.md` in full.
2. `git init -b main`; committed the planning docs as the base (`14d44d6`), created `develop` from it, then `contract/initial-models`.
   Local-only ignores (`.venv`, caches, `backend/uv.lock`) went into `.git/info/exclude`, not `.gitignore`, because `.gitignore` is M4's.
3. Created temporary `backend/pyproject.toml` and ran `uv sync` (fastapi 0.168.3, pydantic 2.14.4, boto3, moto, pytest, ruff, mypy, hypothesis).
4. **Experiment before coding:** `strict=True` + `alias_generator` on a model with an enum field.
   - `model_validate_json('{"st":"a","amountX":500}')` → OK.
   - `model_validate(json.loads(...))` → **FAIL**: `Input should be an instance of S [type=is_instance_of]`.
   - Stopped and asked the owner (D5).
5. Wrote the contract package (§4). Ruff and mypy are clean.
6. Wrote tests (§5). Found and fixed a ruff configuration problem: ruff picked up extra rules from outside the project, so the rule set is now pinned in `backend/pyproject.toml` (`E, F, I, B, UP`).
7. Updated `docs/INTEGRATION_CONTRACT.md` (§1 strictness row, §5 base snippet) and `CHANGELOG.md` (C-7) on the contract branch.

**2026-12-19 session (M2.2):**

8. M4's repo is no longer empty. Added `origin`, `git fetch` (read only). Histories had diverged (O8): `origin/develop` is `ce6ca2f`, not my `14d44d6`.
9. Kept a safety branch `backup/contract-initial-models-pre-rebase`, then replayed my two contract commits onto `origin/develop` with `git cherry-pick` (clean, no conflicts: `CHANGELOG.md`, `INTEGRATION_CONTRACT.md` and `AGENTS.md` are identical in both bases).
10. Removed my temporary `backend/pyproject.toml` (D2); M4's root `pyproject.toml` applies. It is stricter (line length 100, ruff `S` rules, Python `<3.13`). Ran `ruff format` on my own contract files, fixed one docstring; 202 contract tests still pass.
11. Created `feature/backend-app-skeleton` from the contract branch and **merged** `origin/feature/infrastructure-settings-logging` into it (merge, not rebase, so M4's commit hashes are preserved and git recognises them once PR #1 lands).
12. Read M4's `settings.py`, `logging.py`, `queue.py`, `factory.py`, `clients.py` before writing code against them.
13. Wrote M2.2 (§4) with tests. Ran mutation checks on the middleware tests: 3 deliberate breaks (origin prefix match, body limit off by 10 bytes, accept any request ID). One survived (streamed body boundary); added a test and confirmed it now fails. Found that on typed-body routes FastAPI rewraps my body-size error into a generic 400; fixed by unwrapping `__cause__` in the HTTP-exception handler, with a regression test.
14. Started the real server as Docker does (`uvicorn backend.app.main:app`) and checked it with curl (§5).
15. Because M4 owns `pyproject.toml`, I did **not** add fastapi/uvicorn/httpx/python-ulid. All checks ran with `uv run --with fastapi --with uvicorn --with httpx --with python-ulid ...` (no repo change). Versions: fastapi 0.168.3, uvicorn 0.58.0, httpx 0.29.0, python-ulid 4.2.0.

**Tool mishaps, for the record:** twice I left a stray empty `python -` line in a shell command. It waited for stdin and hung the command. I stopped only those two processes (PIDs 37220, 26832), which I had started. No files were affected.

## 4. What was built

All under `backend/app/contracts/`, mirroring INTEGRATION_CONTRACT §3–§8:

| File | Content |
|---|---|
| `enums.py` | All 14 enums from §3 (`JobStatus`, `StageName`, `StageState`, `QtyStatus`, `StandardUnit` incl. `PIECE`, `EvidenceKind`, `Provenance` incl. `USER`, `ObservationKind`, `ClarificationKind/Status`, `AnswerChoice`, `ValidationStatus`, `RecipeAuthor`, `ExportFormat`). |
| `errors.py` | `ErrorCode` (18 codes), `ERROR_HTTP` (status + default retryable per §7 table), `ApiError(code, message, *, retryable, details, status)`. |
| `state_machine.py` | `ALLOWED`, `TERMINAL`, `ACTIVE`, `can_transition`, `check_transition`, `InvalidStateTransition` (an `ApiError`, 409), `can_retry`. |
| `models.py` | `ContractModel` base and every model in §5.1–§5.6, with the **Quantity invariant** and `Evidence` reference validator. Plus `RecipeResponse`, `ErrorBody`, `ErrorResponse` (see Open items). |
| `ports.py` | Protocols `ObjectStore`, `JobQueue`, `JobRepository`, `Transcriber`, `VisionModel`, `TextModel`, `Embedder`; frozen dataclasses `StageContext`, `StageResult`, `QueueMessage`. |

Conventions implemented: camelCase on the wire via alias generator, `populate_by_name=True`, `extra="forbid"`, strict scalar types (`Num`, `Count`, `Flag`, `Seconds`, `Confidence`), seconds rounded to 3 decimals, nullable fields required-but-nullable exactly as written in §5 (the contract says "null, never omitted").

Replaced: the temporary `backend/pyproject.toml` is gone; M4's root file applies.

**M2.2 (`feature/backend-app-skeleton`):**

| File | Content |
|---|---|
| `backend/app/main.py` | `create_app(settings=None)`; lazy module-level `app` (so `uvicorn backend.app.main:app` works but importing `create_app` needs no full environment). Docs/OpenAPI UI only when `ENV=dev`. Logging is configured only for the real server, not in `create_app` (it would replace pytest's log handler). |
| `backend/app/api/middleware.py` | `RequestContextMiddleware` (X-Request-Id: ULID, or the caller's if it matches `[A-Za-z0-9_-]{1,64}`; one metrics-only access-log line using the route template), `BodyLimitMiddleware` (256 KB, by Content-Length and by counting streamed bytes, 400 `invalid_request`), `OriginCheckMiddleware` (every non-GET/HEAD/OPTIONS must send `Origin == APP_ORIGIN`, else 403 `invalid_request`). Pure ASGI. |
| `backend/app/api/errors.py` | One envelope builder and handlers for `ApiError`, validation (400, field `loc`/`msg`/`type` only, never the input), HTTP 404/405, boto `ClientError` (throttling to 503 retryable; others to 500, no ARNs), `BotoCoreError` (503 retryable), and catch-all (500, no stack trace). `Retry-After` on 429. |
| `backend/app/api/deps.py` | `get_settings`. |
| `backend/app/api/routers/health.py` | `/healthz`; `/readyz` checks DynamoDB `DescribeTable`, S3 `HeadBucket` and (in `QUEUE_MODE=sqs`) SQS `GetQueueAttributes`, 2 s each, in parallel; 503 lists only the failing dependency names. |
| `backend/tests/api/` | `conftest.py`, `test_errors.py`, `test_middleware.py`, `test_health.py` (37 tests). |

## 5. Verification (real output)

Commands run from `c:\VSC\work\winter-hack`:

```
uv run --project backend pytest backend/tests -q --cov=backend/app/contracts
→ 202 passed, 5 skipped in 1.73s
   enums.py 100%  errors.py 100%  models.py 100%  ports.py 100%  state_machine.py 100%   (TOTAL 100%)
cd backend: uv run ruff check app tests   → All checks passed!
cd backend: uv run mypy app               → Success: no issues found in 6 source files
```

**2026-12-19, M2.2 (from `c:\VSC\work\winter-hack`, with the `--with` dependencies from step 15):**

```
pytest backend/tests -q                         -> 258 passed, 5 skipped, 1 warning in 7.91s
   (37 are M2.2 tests; 202 contract tests; the rest are M4's; 5 skips unchanged)
ruff check backend/app backend/tests scripts    -> All checks passed!
mypy (M4 config: backend/app + scripts)         -> Success: no issues found in 30 source files
real server: uvicorn backend.app.main:app (PIPELINE_MODE=fixture QUEUE_MODE=local ENV=demo)
   GET  /healthz            -> 200 {"status":"ok"} + X-Request-Id
   POST /api/v1/jobs, no Origin -> 403 invalid_request envelope
   GET  /api/v1/nope        -> 404 not_found envelope
   GET  /docs (ENV=demo)    -> 404
   log lines: JSON, route "unmatched" or template, no raw path
```

Caveats: `/readyz` was tested against **moto**, never real AWS. The warning is Starlette saying `httpx` with its TestClient is deprecated in favour of `httpx2` (O10).

The 5 skipped tests are `test_fixtures_valid.py`: **skipped because M3's fixtures do not exist**, not because they pass. They have not been exercised.

| Test file | Covers |
|---|---|
| `test_quantity.py` | 6 valid and 13 invalid Quantity cases; every `StandardUnit` rejected for `estimated`; `PIECE` is exact; camelCase round trip; string amounts not coerced. |
| `test_state_machine.py` | All 121 (current, new) pairs checked against an independently written expectation; dead ends; `can_retry` table. |
| `test_models.py` | Dict validation with enum strings (regression for C-7); alias round trip; unknown fields rejected; required-nullable; no string→number coercion; seconds rounding; `Evidence` reference rules; error envelope; every `ErrorCode` has an HTTP status and matches the §7 table. |
| `test_ports.py` | Frozen dataclasses; `StageContext` field order; a structural `JobQueue` implementation. |
| `test_fixtures_valid.py` | Loads M3's fixtures and checks recipe invariants 1–5. **Skipped until fixtures exist.** |

## 6. Status against the M2.1 completion criteria

| Criterion (handoff M2.1) | Status |
|---|---|
| Contract package implemented per §3–§8 | Done (with the C-7 deviation and the Open items below) |
| `test_fixtures_valid.py` written | Written; **not exercised** (no fixtures) |
| `export_openapi.py` and `contracts/openapi.json` | **Not done.** The app factory now exists (M2.2), but there are no `/api/v1` routes yet, so an export would be empty. Planned once M2.3 and M2.5 add routes. |
| PR approved by M1, M3, M4; §12 signed | **Pending.** Nothing is pushed; no other member has reviewed. |
| CI green | **Not applicable yet.** M4's CI does not exist. |

## 7. Open items (need an answer; none were assumed silently)

| # | Item | What I did meanwhile | Who decides |
|---|---|---|---|
| O1 | `QueueMessage` is named in §8.1 but never defined. | Minimal frozen dataclass `(job_id, attempt, receipt_handle)`. The body shape comes from the M4 handoff (`{"jobId","attempt"}`). | M4 |
| O2 | `Settings`, `CallBudget`, `JobLogger`, `VisionWindowInput/Output` are owned by M3/M4 and do not exist. | Typed as `Any` placeholders in `ports.py` with the owner named in comments. | M3 / M4 |
| O3 | `ErrorResponse`, `ErrorBody`, `RecipeResponse` are in the M2 prompt / §6–§7 but not defined in §5. | Defined from the §7 JSON and §6 text. | M2 + M1 |
| O4 | `frames.json` and `observations.json` fixture shapes (bare list vs object) are not specified in §10. | Those two files are **not** validated yet; `evidence_bundle.json` already covers both. | M3 |
| O5 | The recipe-invariant checker (§5.5 invariants 1–5) exists only inside `test_fixtures_valid.py`. M2.7 will need it in a service and M3's validator needs it too. | Kept test-local; not promoted to a shared module. | M2 + M3 |
| O6 | `processing_failed`, `transcription_failed`, `model_throttled` have no HTTP status in §7 (they live in `Job.error`). | Mapped to 500 if ever raised as an `ApiError`. | M2 |
| O7 | Required-but-nullable fields (e.g. `Job.error`, `Evidence.utterance_id`) mean every fixture and worker write must include the key explicitly. This follows §5 literally. | Implemented literally. Worth confirming M3/M4 expect this. | M3 / M4 |
| O8 | The base commit on `main` contains the planning docs. M4's real first commit may differ, so histories can diverge. | Local only. To deliver, rebase or cherry-pick the contract commits onto M4's real `develop`. | M4 / owner |
| O9 | `backend/uv.lock` is ignored locally; lock files are M4's. | Not committed. | M4 |

| O10 | **M4 owns `pyproject.toml`** and it has no web dependencies. Needed: `fastapi`, `uvicorn`, `python-ulid`, and for tests an HTTP client (Starlette warns `httpx` is deprecated for `TestClient` in favour of `httpx2`; I used `httpx` 0.29.0, which works). | Ran everything with `uv run --with ...`; changed no M4 file. | M4 |
| O11 | M2.2 rules where the docs are ambiguous. (a) Validation errors: prompt says "400 or 422"; I used **400 `invalid_request`** (the §7 table). (b) `ClientError` `ConditionalCheckFailed`: prompt says map to "the appropriate 409", but the right code (`version_conflict` vs `invalid_state_transition`) depends on the call site, so the global handler does **not** map it; repositories (M2.4) will catch it and raise the specific `ApiError`. An unhandled one falls through to 500. (c) Docs/OpenAPI UI only when `ENV=dev`. (d) Caller `X-Request-Id` accepted only if it is a short safe token. | Implemented as written here | M2 (owner to confirm) |
| O12 | **Withdrawn (my error).** I first recorded that `delete_job` was missing from the contract's `JobRepository` Protocol, and asked the owner to approve a contract change (C-8). I had read a truncated listing: `delete_job` is in §8.1 and in `ports.py` (line 74). No contract change was made or is needed; the owner's approval was given on my wrong premise and was not acted on. | None | closed |
| O13 | M4's base commit omits `docs/API.md` (M2's), `prompts/` and `handoffs/` for M1-M3, `docs/PRD.md`, `AI_PIPELINE.md`, etc. M4 kept only its own. M2 needs `docs/API.md` back. | Read them from my backup branch. Will restore `docs/API.md` (M2-owned) when I next edit it. | M4 / owner |
| O14 | `QueueMessage` now has a real definition with `receive_count`; my provisional 3-field copy in `contracts/ports.py` is stale. The `Any` placeholders for `Settings`/`JobLogger` can be real imports. | Left unchanged: those imports only exist on M4's PR #1 branch, so doing it on the contract branch now would break it. Do it as a contract-branch change **after PR #1 merges**. | M2 |
| O15 | `/readyz` rebuilds three boto clients on every call and abandoned timed-out threads finish in the background. Fine for a 10 s Docker healthcheck; revisit if M4 polls faster. The in-process 120 req/min limit (M2.9) will be per uvicorn worker (Docker uses `--workers 2`). | None | M2 |
| O16 | **Contract gap (needs a `contract/*` PR, M2 decides as schema owner).** API.md §2.11 says a user quantity edit is `confirmed` with an auto-created user clarification, but `Clarification.evidenceIds` requires at least one id. A user-added ingredient (or one without evidence) has nothing to cite. | `update_ingredient`/`add_ingredient` with a confirmed quantity on an evidence-less ingredient returns **422** ("leave it as unknown"). Proposal: allow `evidenceIds: []` when the clarification was created by the user (e.g. `kind: missing_info`, or a new `createdBy` field). | M2 (+ M1, M3 approve) |
| O17 | `reorder_steps` necessarily breaks invariant 3's "startS does not decrease" rule. | The start-order check is skipped for versions where the user reordered steps; order numbering 1..n is still enforced. | M2 / M3 |
| O18 | `revert_enqueue` (QUEUED → UPLOADED after a failed enqueue, API.md §2.3) is not in the state machine's `ALLOWED`. | Narrow repository method, conditional on QUEUED; add the pair to `ALLOWED` in the next contract PR. | M2 |
| O19 | `CreateJobRequest.contentType` is a `Literal`, so an unsupported type is a 400 validation error, not 422 `unsupported_codec` as API.md §2.2 says. | Kept the contract; M1 maps both. Fix in API.md or the contract. | M2 + M1 |

### 7a. Who should define the types the contract uses but does not define

Looked up in `docs/`, `prompts/` and `handoffs/`. "Source" is where the docs assign it.

| Type | Used by | Owner per docs | Source | Status in M2's package |
|---|---|---|---|---|
| `Settings` | `StageContext.settings` | **M4** | `docs/ENVIRONMENT.md` §6, `IMPLEMENTATION_PLAN.md`, M4 prompt §7.4 (`backend/app/core/settings.py`) | `Any` placeholder |
| `JobLogger` | `StageContext.log` | **M4** | M4 prompt §7.5 ("Export `get_logger` and `JobLogger`", `core/logging.py`) | `Any` placeholder |
| `QueueMessage` | `JobQueue.receive/extend/ack` | **M4** (implements the queue). The docs never define its fields. | `INTEGRATION_CONTRACT.md` §8.1 only | Provisional dataclass `(job_id, attempt, receipt_handle)` |
| `CallBudget` | `StageContext.budget` | **M3** | `AI_PIPELINE.md` (`context.py`), `SECURITY.md` risk 12, M3 prompt | `Any` placeholder |
| `VisionWindowInput` / `VisionWindowOutput` | `VisionModel` | **M3** | M3 prompt §11 ("You own the model I/O schemas"), `AI_PIPELINE.md` §4.2 | `Any` placeholder |
| `StageError` | stage seam (not imported by contracts) | **M3** | `AI_PIPELINE.md`, M3 prompt §17; M4 prompt §11 ("Never redefine") | not in contracts |
| `ErrorResponse`, `ErrorBody` | every route's `responses=` | **M2** | `docs/API.md` §5 (M2-owned doc) and the M2 prompt's own model list | defined in `models.py` from the §7 JSON |
| `RecipeResponse` | `GET /recipe` | **M2** | `INTEGRATION_CONTRACT.md` §6 text, endpoint is M2's | defined in `models.py` from §6 |

**What each owner needs to do (message to send):**

- **M4:** (1) define `QueueMessage` fields and confirm `(job_id, attempt, receipt_handle)` or give the real ones; (2) provide `Settings` and `JobLogger` in `core/`; (3) tell M2 the import paths so the `Any` placeholders in `contracts/ports.py` can be replaced with real types (a contract-branch change, §11). M2 is **waiting on M4's `Settings`, logger and adapters before M2.2** (D7).
- **M3:** provide `CallBudget`, `VisionWindowInput/Output` and `StageError` in `pipeline/`, and the golden fixtures. Also answer O4 (shape of `frames.json` / `observations.json`) and O7 (fixtures must include every nullable key).
- **M1:** confirm `ErrorResponse` / `RecipeResponse` shapes before OpenAPI types are generated.

## 8. Next steps (M4 is no longer blocking; D7 is resolved)

1. **M2.4 repository first**, because M4's worker is blocked on `make_job_repository(settings)` (`delete_job` is already in the contract, O12). Then M2.3 sessions/auth, M2.5 jobs API, M2.6 lifecycle, M2.7 recipes/answers/versions, M2.8 export/delete, M2.9 hardening.
2. `export_openapi.py` + `contracts/openapi.json` once there are `/api/v1` routes.
3. After PR #1 merges: swap the `Any` placeholders and `QueueMessage` in `contracts/ports.py` for M4's real types (O14).
4. Re-run `test_fixtures_valid.py` as soon as M3's fixtures land and record the real result here.
5. Nothing is pushed (D8). Delivering means: contract branch PR first, then the feature branch.

## 9. Integration notes for the other members

- **M1:** wire format is camelCase; nullable fields are always present as `null`. `contracts/openapi.json` is not available yet.
- **M3:** `Quantity` rejects `estimated` + a standard unit at construction time. Enum strings load from plain dicts. Write fixtures with every nullable key present.
- **M4:** `JobRepository`, `ObjectStore`, `JobQueue` Protocols and `StageContext`/`StageResult` are in `backend/app/contracts/ports.py`. Please confirm `QueueMessage` (O1).
- **All:** C-7 (no model-level strict) needs your approval at G0 sign-off.

## 10. Completion report (handoff §J) — to fill at hand-over

| Item | Report |
|---|---|
| Features implemented | M2.1 contract package (in review) |
| Files created | see §4 and §5 |
| Files modified | `CHANGELOG.md` (C-7), `docs/INTEGRATION_CONTRACT.md` (§1, §5 base) |
| Tests executed / results | §5 |
| Known bugs | none known; fixture test unexercised |
| Outstanding work | §8 |
| Branch / commit | `contract/initial-models` (rebased onto `origin/develop`) and `feature/backend-app-skeleton`; hashes in `git log` (rewritten by the rebase, so the old `5b47ed4` no longer exists on these branches) |
