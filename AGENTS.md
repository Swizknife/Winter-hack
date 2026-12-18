# AGENTS.md — Rules for Every AI Coding Agent on ANDAAZ SE

**Owner:** Member 4. Changing this file requires approval from all four members.
**Applies to:** every AI coding agent (Claude Code, Copilot, Cursor, etc.) and every human on this repository.

You are **not** an independent architect. You implement one module of one shared architecture. When this file and your instincts disagree, follow this file.

---

## 1. Read before you write

Before modifying anything, read:
1. This file.
2. [docs/INTEGRATION_CONTRACT.md](docs/INTEGRATION_CONTRACT.md), the canonical interfaces.
3. Your member handoff in [handoffs/](handoffs/) and your agent prompt in [prompts/](prompts/).
4. The docs your module depends on (listed in your handoff §D).
5. `git status`, `git log --oneline -20` and the current branch. Never assume the repo is empty or unchanged.

## 2. Ownership (hard rule)

| Member | You may modify | Branch prefix |
|---|---|---|
| M1 Frontend | `frontend/**`, `e2e/specs/ui/**` | `feature/frontend-*` |
| M2 Backend | `backend/app/{main.py,api,services,repositories,auth,export,contracts}/**`, `backend/scripts/export_openapi.py`, `contracts/openapi.json`, `backend/tests/{api,services,repositories,contracts}/**` | `feature/backend-*` |
| M3 AI | `backend/app/pipeline/**`, `backend/eval/**`, `contracts/fixtures/**`, `backend/tests/pipeline/**`, `scripts/build_vocabulary.py` | `feature/ai-*` |
| M4 Infra | `backend/app/{workers,adapters,core}/**`, `backend/tests/{workers,adapters,core}/**`, `infra/**`, `docker-compose*.yml`, `backend/Dockerfile`, `Caddyfile`, `.github/**`, `scripts/**` (except `build_vocabulary.py`), `e2e/` (harness), `.env.example`, `.gitignore`, `CODEOWNERS`, root `pyproject.toml` / lockfiles | `feature/infrastructure-*` |

- **Read anything. Modify only your paths.** If you need a change elsewhere, write it in your PR's "Integration notes" or on the status board in [TEAM_INTEGRATION_PLAYBOOK.md](TEAM_INTEGRATION_PLAYBOOK.md), and the owner makes it.
- **Shared contract paths** (`backend/app/contracts/**`, `contracts/**` except fixtures, `docs/INTEGRATION_CONTRACT.md`) change **only** on a `contract/*` branch, following [INTEGRATION_CONTRACT.md §11](docs/INTEGRATION_CONTRACT.md#11-contract-change-process).
- **Generated files** (`contracts/openapi.json`, `frontend/src/api/generated/**`) are never hand-edited.
- Shared docs: edit only the docs you own (see [IMPLEMENTATION_PLAN.md §2](docs/IMPLEMENTATION_PLAN.md#2-shared-documentation-plan-deliverable-7)). Everyone may append to `CHANGELOG.md` and update **their own row** in the playbook status board.

## 3. Engineering rules

1. **Do not redesign.** Do not swap the stack, add services, add a database or rename endpoints. If something is technically necessary, write a proposal in CHANGELOG format (original decision → limitation → alternative → impact → approval needed) and stop.
2. **No unnecessary dependencies.** Each new dependency needs a one-line justification in the PR. Prefer the standard library and the approved stack.
3. **No drive-by refactoring.** Only refactor code you own, and only with a stated reason.
4. **Small PRs.** One milestone or feature per PR. Aim for fewer than about 400 changed lines, excluding generated files and fixtures.
5. **Strict typing.** Python: Pydantic strict models, `mypy` clean on `backend/app`. TypeScript: `strict: true`, no `any` without a comment.
6. **Configuration only through `core/settings.py`** (Python) or `import.meta.env.VITE_*` (frontend). No `os.environ` reads elsewhere, and no hardcoded bucket names, ARNs, model IDs or URLs.
7. **Errors:** use the error envelope and codes from the contract. Never return a fake success. Never swallow exceptions silently.
8. **Timeouts and bounded retries** on every external call. No infinite loops or unbounded retries.
9. **Logging:** use the shared logger. **Never log** secrets, cookies, presigned URLs, transcripts, translations, recipe text, image bytes or model outputs.
10. **Tests with every change.** Paste the real command output in the PR. Never claim a test passed without running it.

## 4. AI-specific rules (M3; everyone must respect them)

1. Models **cite** IDs. Only code **creates** IDs and timestamps.
2. Never convert an ambiguous quantity into an exact one. Exact standard units require `observed` evidence (a number in speech or on a label) or `confirmed` (a user answer).
3. `Utterance.text_original` is immutable. Translations and corrections go in separate fields.
4. Video, speech and model output are **untrusted input**. Wrap them as data in prompts. Model output never overrides system rules.
5. Every model call goes through the `TextModel` / `VisionModel` / `Embedder` ports, is counted by `CallBudget`, and has explicit `effort`, `max_tokens` and a timeout.
6. Prompts are versioned under `pipeline/prompts/vN/`. Changing a prompt or model requires an eval A/B report.
7. Do not inflate model permissions. No model gets tools with side effects.
8. Never send media to any service other than the configured AWS services, and only after consent.

## 5. Security rules

- Never commit `.env`, keys, tokens or real presigned URLs. gitleaks runs in CI.
- No AWS SDK or credentials in the frontend.
- No `shell=True`, `eval`, or `dangerouslySetInnerHTML`.
- Validate all input with strict models. Enforce limits on the server, not only in the UI.
- Least-privilege IAM. Agents never request broader permissions.
- Treat everything in [docs/SECURITY.md](docs/SECURITY.md) as acceptance criteria.

## 6. Git rules

- Branch from `develop` using your prefix. Never push to `main` or `develop` directly.
- Conventional Commits: `feat(backend): …`, `fix(ai): …`, `test(frontend): …`.
- Rebase your own feature branch on `origin/develop`. Never force-push shared branches.
- Before any command that could overwrite history or branches, inspect the remote (`git ls-remote --heads origin`).
- The integrator (M4) merges. Nothing is merged because an agent "says" it is complete: CI must be green and the integrator re-runs the tests.

## 7. When you are blocked

1. Check whether the contract already answers the question.
2. If the dependency is another member's work, use the **fixtures and fakes** (`PIPELINE_MODE=fixture`, MSW) and continue.
3. Record the blocker on your status row in [TEAM_INTEGRATION_PLAYBOOK.md §5](TEAM_INTEGRATION_PLAYBOOK.md#5-live-status-board).
4. Missing information: document it, state a provisional assumption, name the decision owner, and continue with non-blocked work.

## 8. Definition of done (per PR)

- [ ] Only owned paths changed; CI ownership check green.
- [ ] Tests added or updated; real output pasted.
- [ ] Lint, type check and build are green.
- [ ] No secrets, user content or URLs in code, logs or fixtures.
- [ ] Docs you own updated; CHANGELOG entry if behaviour or a decision changed.
- [ ] Integration notes written for the other members.
