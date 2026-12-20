# TEAM_INTEGRATION_PLAYBOOK.md — Parallel Work and Final Integration

**Owner:** Member 4 (integrator). **Every member updates their own row in §5.**
This is the one file that governs how four members and four AI coding agents work **in parallel** and then **integrate at the end** into one application.

---

## 1. Team table

| Member | GitHub handle | Role | Owned paths (summary) | Branch prefix | Handoff | Agent prompt |
|---|---|---|---|---|---|---|
| M1 | _assign_ | Frontend & product experience | `frontend/**`, `e2e/specs/ui/**` | `feature/frontend-*` | [handoff](handoffs/HANDOFF_MEMBER_1_FRONTEND.md) | [prompt](prompts/AGENT_PROMPT_MEMBER_1_FRONTEND.md) |
| M2 | _assign_ | Backend & application platform | `backend/app/{main.py,api,services,repositories,auth,export,contracts}`, `contracts/openapi.json` | `feature/backend-*` | [handoff](handoffs/HANDOFF_MEMBER_2_BACKEND.md) | [prompt](prompts/AGENT_PROMPT_MEMBER_2_BACKEND.md) |
| M3 | _assign_ | AI & multimodal processing | `backend/app/pipeline/**`, `backend/eval/**`, `contracts/fixtures/**` | `feature/ai-*` | [handoff](handoffs/HANDOFF_MEMBER_3_AI.md) | [prompt](prompts/AGENT_PROMPT_MEMBER_3_AI.md) |
| M4 | _assign_ | AWS, infra, workers & integration | `backend/app/{workers,adapters,core}`, `infra/**`, compose, Docker, CI, `scripts/**` | `feature/infrastructure-*` | [handoff](handoffs/HANDOFF_MEMBER_4_INFRASTRUCTURE.md) | [prompt](prompts/AGENT_PROMPT_MEMBER_4_INFRASTRUCTURE.md) |

Collaborators on the repo: `Swizknife`, `kushwaha-aryan`, `Anjali845-git`, `lowkeyprisha`. The project lead fills in the handle column before G0. Full path ownership is in [AGENTS.md §2](AGENTS.md#2-ownership-hard-rule).

## 2. Parallel lanes per phase

Each lane can run without waiting for the others, because it **consumes fixtures, fakes or mocks** in place of the other members' unfinished work.

| Phase | M1 Frontend | M2 Backend | M3 AI | M4 Infra/Integration |
|---|---|---|---|---|
| **G0** | Tokens; `gen:api`; MSW on fixtures | Contract models, state machine, errors, OpenAPI | Golden fixtures, label schema | First commit, skeleton, CI, CODEOWNERS, `develop` |
| **P1** | Shell, design system, `/new` upload (MSW) | Sessions, `POST /jobs`, presign, `start`, `GET /jobs*`, rate limits (moto) | Normalize, frames + PTS, Transcribe parse, numerals, lexicon v0, model spike | Terraform, smoke test, settings, logging, adapters, Docker/Compose/Caddy |
| **P2** | `/jobs/:id` timeline (mock job states) | Repo A10–A16, retry, cancel, media, readyz | Dense frames, speech normalize, vision, embeddings, align, fakes | Worker runner, lease, checkpoints, retries, DLQ, cancel |
| **P3** | Review studio on mocks | Answers/versions, export, delete | Synthesis, validation, verifier, calibration, eval harness, **baseline** | Eval CI, real-AWS worker run |
| **P4** | Evidence drawer, editors, recipe page, print, cook mode → **switch to the real API** | Support the switch, fix contract issues | Accuracy enhancements A/B | E2E harness (Playwright, Compose fixture) |
| **P5** | a11y, error states, conflict UX | Security hardening, concurrency tests | Guardrails, prompt caching, A/B reports | Security audit, redaction, budgets, failure-case E2E |
| **P6** | Mobile checks, demo polish | Bug fixes | Final eval report | Final integration, real E2E, release checklist, verdict |
| **Eval data (all)** | Record + label 2–3 videos | Record + label 2–3 videos | Record + label + review all | Record + label 2–3 videos |

**What each member mocks:**
- M1 mocks the whole API with MSW from `contracts/fixtures/gajar_ka_halwa/*`.
- M2 mocks AWS with moto and uses `QUEUE_MODE=local`.
- M3 develops stages against local media and the fakes, then real AWS with their profile.
- M4 runs the worker with `PIPELINE_MODE=fixture` (fake stages) until M3's stages land.

## 3. Interface seams (producer → consumer)

| Seam | Producer | Consumer | Defined in | Verified by |
|---|---|---|---|---|
| Pydantic contract models, enums, errors, state machine | M2 | M1 (via OpenAPI/TS), M3, M4 | [INTEGRATION_CONTRACT.md §3–§7](docs/INTEGRATION_CONTRACT.md) | `test_fixtures_valid.py`, mypy |
| OpenAPI → TypeScript types | M2 (`openapi.json`) | M1 (`schema.ts`) | [API.md §5](docs/API.md#5-openapi-generation) | CI drift checks |
| `JobRepository` | M2 | M4 (worker), M3 (`run_validate` writes v1) | [§8.1](docs/INTEGRATION_CONTRACT.md#81-ports-owner-m4-defines-aws-adapters-m2-owns-jobrepository-m3-owns-model-ports) | Repository tests (moto) |
| `STAGES` + `run_*` (`StageContext` → `StageResult`) | M3 | M4 runner | [§8.2](docs/INTEGRATION_CONTRACT.md#82-pipeline-stage-seam-m3-produces-m4-consumes) | Worker integration test (fixture mode) |
| `ObjectStore`, `JobQueue` adapters, boto3 client factory | M4 | M2, M3 | §8.1 | Adapter tests |
| `Settings` and environment variables | M4 | Everyone | [ENVIRONMENT.md](docs/ENVIRONMENT.md) | Settings tests, fail-fast |
| Golden fixtures | M3 | Everyone | [§10](docs/INTEGRATION_CONTRACT.md#10-golden-fixtures-owner-m3-due-at-g0) | Fixture validation test |
| Shared logger (`core/logging.py`) | M4 | Everyone | [SECURITY.md #25](docs/SECURITY.md) | Redaction test |
| HTTP API | M2 | M1 | [API.md](docs/API.md) | API tests + E2E |

## 4. Sync points

| When | What | Who | Output |
|---|---|---|---|
| G0 | Contract review and sign-off | All | Signed [INTEGRATION_CONTRACT.md §12](docs/INTEGRATION_CONTRACT.md#12-sign-off-g0) |
| End of each phase | **Integration rehearsal on `develop`**: all merged work runs together in Compose (fixture mode, then AWS from P3) | M4 leads, all attend | Rehearsal note in §7 with pass/fail |
| Any time | Contract change request | Requester → M2 + affected | `contract/*` PR ([§11](docs/INTEGRATION_CONTRACT.md#11-contract-change-process)) |
| Gate exit | Gate review against the [IMPLEMENTATION_PLAN.md §3](docs/IMPLEMENTATION_PLAN.md#3-roadmap-phases-milestones-and-gates) exit criteria | All | Tag `g{n}` on `main` |
| Before P6 | Code freeze on features. Only fixes after this | All | n/a |

## 5. Live status board

Each member edits **only their own row**. Update it at least whenever you open or merge a PR or get blocked.

| Member | Branch(es) in flight | Last commit (hash) | Current milestone | Gate status | Blockers | Contract changes requested | Updated |
|---|---|---|---|---|---|---|---|
| M1 | | | | G0 ☐ G1 ☐ G2 ☐ G3 ☐ G4 ☐ G5 ☐ G6 ☐ | | | |
| M2 | `feature/backend-versioning`, `feature/backend-export-delete`, `contract/openapi`, `feature/backend-hardening` | see PRs | M2.1–M2.9 code complete; hand-over in handoff §J | G0 ☐ G1 ☐ G2 ☐ G3 ☐ G4 ☐ G5 ☐ G6 ☐ (M4 checks gates) | Real-AWS run (G3) | C-8 (O16–O19) | 2026-12-20 |
| M3 | | | | G0 ☐ G1 ☐ G2 ☐ G3 ☐ G4 ☐ G5 ☐ G6 ☐ | | | |
| M4 | | | | G0 ☐ G1 ☐ G2 ☐ G3 ☐ G4 ☐ G5 ☐ G6 ☐ | | | |

**Eval dataset tracker:**

| Video ID | Recorded by | Consent on file | Labeled by | Reviewed by | Split |
|---|---|---|---|---|---|
| | | ☐ | | | |

## 6. Final integration runbook

Executed by **M4** on a fresh clone. After every merge step, run the listed tests and paste the output into §7. If a step fails, stop: the owner fixes the problem on their branch, and the step is repeated.

```bash
# 0. Fresh state
git clone https://github.com/Swizknife/Winter-hack.git andaaz-int && cd andaaz-int
git fetch --all --prune
git switch develop && git pull --ff-only
git ls-remote --heads origin                      # confirm the branch list; never overwrite

# 1. Inspect all four member branches
for b in $(git branch -r | grep -E 'origin/feature/(frontend|backend|ai|infrastructure)-'); do
  echo "== $b"; git log --oneline origin/develop..$b | head -20; git diff --stat origin/develop...$b | tail -1
done

# 2–3. Review diffs and validate ownership boundaries
python scripts/check_ownership.py --base origin/develop --branch <branch>   # must print OK

# 4. Review shared contracts (no drift)
uv run python -m backend.scripts.export_openapi > /tmp/openapi.json && diff -q /tmp/openapi.json contracts/openapi.json
uv run pytest backend/tests/contracts -q

# 5. Module tests on each branch (run on the PR head)
gh pr checks <pr-number>                         # CI must be green; then re-run locally:
git switch --detach <branch> && uv run pytest backend/tests -q && (cd frontend && npm ci && npm test -- --run)

# 6. Merge backend + schema foundations (M2)
git switch develop && git merge --no-ff origin/feature/backend-<topic> -m "merge: backend foundations"
uv run pytest backend/tests -q

# 7. Integrate AI processing (M3)
git merge --no-ff origin/feature/ai-<topic> -m "merge: AI pipeline"
uv run pytest backend/tests -q && uv run python -m backend.eval.run_eval --config baseline --split dev --mode replay

# 8. Integrate workers + AWS services (M4)
git merge --no-ff origin/feature/infrastructure-<topic> -m "merge: worker and infrastructure"
uv run pytest backend/tests -q && uv run python scripts/aws_smoke.py

# 9. Integrate frontend APIs (M1)
git merge --no-ff origin/feature/frontend-<topic> -m "merge: frontend"
(cd frontend && npm ci && npm run gen:api && git diff --exit-code src/api/generated && npm test -- --run && npm run build)

# 10. Configure deployment
docker compose -f docker-compose.yml -f docker-compose.fixture.yml up -d --build

# 11. Full application tests
(cd e2e && npm ci && npx playwright test)        # fixture E2E incl. axe
docker compose down -v && docker compose up -d --build   # real AWS
#   → run TESTING.md §4 gajar ka halwa steps 1–22 + failure cases; record evidence in §7

# 12. Resolve integration failures → owners fix on their branches → repeat from the failing step

# 13. Security checks
gitleaks detect --no-banner && uv run pip-audit && (cd frontend && npm audit --audit-level=high)
bash scripts/check_bundle_secrets.sh && uv run pytest backend/tests -k "ownership or redaction" -q

# 14. Final acceptance → release
git push origin develop
gh pr create --base main --head develop --title "release: v1.0.0" --body-file docs/release-notes.md
# after the acceptance checklist is evidenced and the verdict is recorded:
gh pr merge --merge && git switch main && git pull && git tag -a v1.0.0 -m "ANDAAZ SE v1.0.0" && git push origin v1.0.0
```

**Rollback:** `git revert -m 1 <merge-commit>` on `develop`. Never reset shared branches.

**Conflict rules:**
- Owned files: the owner resolves them.
- Shared append-only files (CHANGELOG, this board): keep both entries.
- Generated files: regenerate them.
- A foreign-path change found during integration: reject it and send it back to the owner.

## 7. Integration test matrix and rehearsal log

| # | Scenario ([TESTING.md §4](docs/TESTING.md#4-end-to-end-system-test-part-17-gajar-ka-halwa)) | Owner | Fixture E2E | Real AWS | Evidence link |
|---|---|---|---|---|---|
| 1 | Gajar ka halwa happy path (22 steps) | M4 + all | ☐ | ☐ | |
| 2 | Invalid upload | M2 | ☐ | ☐ | |
| 3 | Oversized video | M2 | ☐ | ☐ | |
| 4 | Unsupported codec | M2 | ☐ | ☐ | |
| 5 | Missing speech | M3 | ☐ | ☐ | |
| 6 | Poor visual evidence | M3 | ☐ | ☐ | |
| 7 | Transcription failure | M3 | ☐ | ☐ | |
| 8 | Bedrock throttling | M3/M4 | ☐ | n/a (fake) | |
| 9 | Duplicate job starts | M2 | ☐ | ☐ | |
| 10 | Worker failure / crash-resume | M4 | ☐ | ☐ | |
| 11 | Retry | M2/M4 | ☐ | ☐ | |
| 12 | Cancellation | M2/M4 | ☐ | ☐ | |
| 13 | Refresh during processing | M1 | ☐ | ☐ | |
| 14 | Version conflicts | M1/M2 | ☐ | ☐ | |
| 15 | Unauthorized access | M2 | ☐ | ☐ | |
| 16 | Deletion (all derived data) | M2/M4 | ☐ | ☐ | |
| 17 | Export failures | M2 | ☐ | n/a (injected) | |

**Rehearsal log:**

| Date | Gate/phase | Branches merged | Result | Issues → owner |
|---|---|---|---|---|
| | | | | |

## 8. Final sign-off

| Member | Completion report (link to handoff §J) | Branch | Final commit hash | Tests evidenced | Sign-off |
|---|---|---|---|---|---|
| M1 | | | | ☐ | ☐ |
| M2 | | | | ☐ | ☐ |
| M3 | | | | ☐ | ☐ |
| M4 | | | | ☐ | ☐ |

**Verdict** (by M4, using the checklist in [PLANNING_DELIVERABLE.md §12](PLANNING_DELIVERABLE.md#deliverable-12--final-acceptance-checklist)):
☐ READY ☐ READY WITH WARNINGS ☐ NOT READY
Evidence: _links to CI run, E2E report, eval report, security check output, release checklist._
