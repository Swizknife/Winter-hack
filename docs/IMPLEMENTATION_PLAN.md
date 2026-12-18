# IMPLEMENTATION_PLAN.md — Roadmap, Checkpoints, Concepts and Git Playbook

| Field | Value |
|---|---|
| Owner | Member 4 |
| Planning style | **Gate-based, no calendar dates** (user decision). The members work in parallel and integrate at the end |
| Related | [TEAM_INTEGRATION_PLAYBOOK.md](../TEAM_INTEGRATION_PLAYBOOK.md) (day-to-day parallel work + final integration) |

---

## 1. Team and ownership summary

| Member | Role | Owns | Handoff | Agent prompt |
|---|---|---|---|---|
| M1 | Frontend & product experience | `frontend/**`, `e2e/specs/ui/**` | [HANDOFF_MEMBER_1_FRONTEND.md](../handoffs/HANDOFF_MEMBER_1_FRONTEND.md) | [AGENT_PROMPT_MEMBER_1_FRONTEND.md](../prompts/AGENT_PROMPT_MEMBER_1_FRONTEND.md) |
| M2 | Backend & application platform | `backend/app/{main.py,api,services,repositories,auth,export,contracts}`, `contracts/openapi.json`, `backend/scripts/export_openapi.py`, `backend/tests/{api,services,repositories,contracts}` | [HANDOFF_MEMBER_2_BACKEND.md](../handoffs/HANDOFF_MEMBER_2_BACKEND.md) | [AGENT_PROMPT_MEMBER_2_BACKEND.md](../prompts/AGENT_PROMPT_MEMBER_2_BACKEND.md) |
| M3 | AI & multimodal processing | `backend/app/pipeline/**`, `backend/eval/**`, `contracts/fixtures/**`, `backend/tests/pipeline/**`, `scripts/build_vocabulary.py` | [HANDOFF_MEMBER_3_AI.md](../handoffs/HANDOFF_MEMBER_3_AI.md) | [AGENT_PROMPT_MEMBER_3_AI.md](../prompts/AGENT_PROMPT_MEMBER_3_AI.md) |
| M4 | AWS, infrastructure, workers & integration | `backend/app/{workers,adapters,core}`, `infra/**`, `docker-compose*.yml`, `backend/Dockerfile`, `Caddyfile`, `.github/**`, `scripts/**` (except `build_vocabulary.py`), `e2e/` harness, `.env.example`, `.gitignore`, `CODEOWNERS`, `pyproject.toml` (root tooling) | [HANDOFF_MEMBER_4_INFRASTRUCTURE.md](../handoffs/HANDOFF_MEMBER_4_INFRASTRUCTURE.md) | [AGENT_PROMPT_MEMBER_4_INFRASTRUCTURE.md](../prompts/AGENT_PROMPT_MEMBER_4_INFRASTRUCTURE.md) |

**Why ownership is split this way:**
- The split follows the PDF's suggested division (p.16) and the dependency graph.
- M2 owns the schemas because the API is the system's public contract.
- M3 owns everything that turns media into evidence, plus evaluation of that evidence.
- M4 owns everything that runs, connects or deploys code, which makes M4 the natural integrator.
- Each critical module has exactly one owner.

## 2. Shared documentation plan (Deliverable 7)

| Document | Owner | Purpose | Depends on | Update responsibility |
|---|---|---|---|---|
| [PRD.md](PRD.md) | M1 | Product requirements, scope, DoD | PDF | M1 on scope changes (team approval) |
| [DESIGN.md](DESIGN.md) | M1 | Tokens, components, screens, a11y | PRD | M1 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | M4 | System design, flows, failure handling | all contracts | M4 when components or flows change |
| [DATABASE.md](DATABASE.md) | M2 | Table, items, access patterns | INTEGRATION_CONTRACT | M2 (contract process) |
| [API.md](API.md) | M2 | HTTP contract | INTEGRATION_CONTRACT | M2 (contract process) |
| [AI_PIPELINE.md](AI_PIPELINE.md) | M3 | Stages, rules, prompts, tests | INTEGRATION_CONTRACT, MODEL_STRATEGY | M3 |
| [MODEL_STRATEGY.md](MODEL_STRATEGY.md) | M3 | Models, outputs, enhancements | EVALUATION | M3 (model change requires an A/B report) |
| [EVALUATION.md](EVALUATION.md) | M3 | Metrics, judges, dataset, gates | MODEL_STRATEGY | M3 |
| [AGENTS.md](../AGENTS.md) | M4 | Rules for all coding agents | all | M4 (team approval) |
| IMPLEMENTATION_PLAN.md (this) | M4 | Roadmap, checkpoints, git | all | M4 |
| [ENVIRONMENT.md](ENVIRONMENT.md) | M4 | Variables, tools, credentials | all | M4 (others request) |
| [TESTING.md](TESTING.md) | M4 | Strategy, commands, E2E | all | M4 + module owners for their sections |
| [DEPLOYMENT.md](DEPLOYMENT.md) | M4 | Local demo + ops | ARCHITECTURE | M4 |
| [INTEGRATION_CONTRACT.md](INTEGRATION_CONTRACT.md) | M4 (process), M2 (schemas) | Canonical interfaces | n/a | Contract process §11 only |
| [SECURITY.md](SECURITY.md) | M4 | Threats, 25 risks, IAM, privacy | all | M4 |
| [COST_MODEL.md](COST_MODEL.md) | M4 | Prices, estimates, controls | MODEL_STRATEGY | M4 + M3 (measured usage) |
| [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) | M4 | Repo state | n/a | M4 at each gate (state delta) |
| [CHANGELOG.md](../CHANGELOG.md) | All, coordinated by M4 | Architectural changes and decisions | n/a | Author of each change; M4 reviews |
| [TEAM_INTEGRATION_PLAYBOOK.md](../TEAM_INTEGRATION_PLAYBOOK.md) | M4 | Parallel lanes, seams, status board, merge runbook | all | **Every member updates their status row** |

## 3. Roadmap: phases, milestones and gates

```
G0 Contracts ─▶ Phase 1 Foundations ─▶ G1 ─▶ Phase 2 Core processing ─▶ G2 ─▶ Phase 3 AI reasoning ─▶ G3
                                                    └──────────── Phase 4 Product experience (on mocks) ─▶ G4 (real API)
G3 + G4 ─▶ Phase 5 Hardening ─▶ G5 ─▶ Phase 6 Release ─▶ G6 (final audit, verdict)
Eval data track (all members): starts Phase 1 ─▶ ≥5 labeled videos by G1 ─▶ baseline by G3 ─▶ A/B through G5 ─▶ final at G6
```

### G0 — Contracts approved (blocks all parallel feature work)
| Member | Deliverables |
|---|---|
| M4 | First commit on `main`: `.gitignore`, `.env.example`, these docs, repo skeleton (empty packages), CODEOWNERS, CI skeleton (gitleaks + ownership + lint). Creates `develop` |
| M2 | `backend/app/contracts/{models,enums,errors,state_machine}.py` implementing [INTEGRATION_CONTRACT.md](INTEGRATION_CONTRACT.md) §3–§7; `export_openapi` script; `contracts/openapi.json`; `test_fixtures_valid.py` |
| M3 | Golden fixtures `contracts/fixtures/gajar_ka_halwa/*`; label schema, labeling guide, consent template |
| M1 | `npm run gen:api` working on `openapi.json`; MSW handlers serving the fixtures; design tokens file |
| **Exit** | All four sign [INTEGRATION_CONTRACT.md §12](INTEGRATION_CONTRACT.md#12-sign-off-g0). Fixtures validate. Generated TS compiles. CI green on `develop` |

### Phase 1 — Foundations (4-way parallel) → G1
| Member | Milestones |
|---|---|
| M1 | App shell, routing, design system components, `/new` upload screen against MSW (validation, consent, preview, progress) |
| M2 | Settings consumption, error envelope, sessions/owner cookie, `POST /jobs` + presign, `POST /start` validation + enqueue, `GET /jobs/{id}`, `GET /jobs`, repository A1–A9, rate limiting |
| M3 | `normalize`, frame extraction with true PTS (VFR test), Transcribe adapter + parser + utterance grouping, numeral parser, lexicon v0 (≥150 entries), G1 model spike (structured outputs on Opus 5.5 via Strands vs Mantle) |
| M4 | Terraform (bucket, queue+DLQ, table, IAM, budget), `aws_smoke.py`, `core/settings.py`, `core/logging.py` (redaction), boto3 client factory, S3/SQS adapters, Dockerfile, Compose (fixture + aws), Caddy |
| All | Record and label 2–3 consented eval videos each |
| **G1 exit** | Smoke PASS on real AWS. A browser upload reaches QUEUED with one SQS message (API + real S3). Frames + transcript produced for one real clip by M3's stage functions (run standalone). At least 5 labeled videos. Model client decision recorded in CHANGELOG |

### Phase 2 — Core processing → G2
| Member | Milestones |
|---|---|
| M3 | `frames_dense`, `speech_normalize`, `vision` (strip, two-pass flag), embeddings adapter, evidence IDs, `align` (temporal mode first), fakes for all ports |
| M4 | Worker runner: receive, claim/lease, heartbeat, stage loop with status mapping, checkpoint skip, retry/backoff, DLQ, cancellation, cleanup, `dlq_inspect.py` |
| M2 | Repository A10–A16, `retry`, `cancel`, `media`, `readyz` |
| M1 | `/jobs/:id` processing timeline (mock polling sequence through fixture job states), reconnect on refresh |
| **G2 exit** | In fixture mode, a job runs end to end through API → queue → worker → all stages → Recipe v1 stored → NEEDS_REVIEW, in Compose. Duplicate-delivery and crash-resume tests pass |

### Phase 3 — AI reasoning → G3
| Member | Milestones |
|---|---|
| M3 | `synthesize`, `validate` (rules + verifier + clarifications + repair bound), hybrid alignment, calibration, self-consistency, eval harness (replay + live), judges + calibration, **baseline report** |
| M4 | Eval CI job (replay guardrails), real-AWS integration run of the worker, budget verification |
| M2 | Answers/edits service + versioning (A10), export JSON/MD, DELETE (full) |
| **G3 exit** | A real video reaches NEEDS_REVIEW with a valid evidence bundle; guardrails met (unsupported-exact = 0, citation validity = 100 %); baseline report (dev + test) committed; judge κ table |

### Phase 4 — Product experience (overlaps Phases 2–3 on mocks) → G4
| Member | Milestones |
|---|---|
| M1 | Review studio (video + transcript + tabs), EvidenceDrawer, IngredientEditor/QuantityEditor, ClarificationCard, autosave + conflict flow, VersionHistory, final recipe page, print view, cook mode, export buttons |
| M1 + M2 | **Switch from MSW to the real API** once M2's recipe/answers/export are merged into `develop` |
| **G4 exit** | The gajar ka halwa fixture flow works in the browser against the real API in fixture pipeline mode. Ownership tests pass. axe has no serious issues |

### Phase 5 — Hardening (all) → G5
Versioning conflicts, export polish, authorization review, deletion completeness, retry handling, rate limits, cost caps, accessibility pass, log redaction verification, A/B evaluations of each accuracy enhancement, prompt caching measurement, security audit (§4 checkpoint 16).
**G5 exit:** every SECURITY.md risk row is verified; A/B reports exist for kept enhancements; the baseline is updated; the failure-case tests from TESTING.md §4 pass.

### Phase 6 — Release → G6
Final integration in the playbook order, real-AWS E2E (all 22 steps + failure cases), mobile checks at 360/768/1440, DEPLOYMENT release checklist, README, demo recording, final eval report, final audit and verdict ([PLANNING_DELIVERABLE.md §12](../PLANNING_DELIVERABLE.md#deliverable-12--final-acceptance-checklist)).

### Overlap and dependency gates
| Can overlap | Why |
|---|---|
| Phase 1 (all four) | Only G0 contracts are needed |
| Phase 4 (M1) with Phases 2–3 | Fixtures and MSW |
| M2 versioning with M3 Phase 3 | Shared models only |
| Eval labeling with everything | Independent |

| Hard dependency | Gate |
|---|---|
| Any feature code | G0 contract sign-off |
| M4 worker integration with real stages | M3 stage functions exist (fakes allowed until then) |
| M1 real-API switch | M2 endpoints merged into `develop` |
| Accuracy enhancement adoption | Baseline report exists (G3) |
| Release | G5 security + guardrails |

## 4. The 20 development checkpoints (Deliverable 8)

| # | Checkpoint | Responsible | Supporting | Phase/Gate | Output | Verification |
|---|---|---|---|---|---|---|
| 1 | PRD creation | M1 | All | G0 | [PRD.md](PRD.md) | Team review; P0 items map to tests in TESTING.md |
| 2 | DESIGN.md creation | M1 | M2 | G0 | [DESIGN.md](DESIGN.md) + `tokens.css` | Contrast check script; component list matches screens |
| 3 | ARCHITECTURE.md | M4 | All | G0 | [ARCHITECTURE.md](ARCHITECTURE.md) | Diagrams match contracts; reviewed by all |
| 4 | DATABASE.md | M2 | M4 | G0 | [DATABASE.md](DATABASE.md) | moto table fixture = Terraform definition |
| 5 | API.md | M2 | M1 | G0 | [API.md](API.md) + `openapi.json` | OpenAPI drift check green |
| 6 | AGENTS.md and coding rules | M4 | All | G0 | [AGENTS.md](../AGENTS.md), CODEOWNERS, ownership CI | Ownership check blocks a test PR touching a foreign path |
| 7 | Implementation planning | M4 | All | G0 | This file + playbook | All four sign off in the playbook |
| 8 | Project setup | M4 | All | G0→G1 | Skeleton, `.gitignore`, `.env.example`, CI, Compose | Fresh clone → `pytest` and `npm test` run green |
| 9 | Feature development | All | n/a | Phases 1–4 | Module features per handoff | Milestone tests per handoff |
| 10 | Database and backend connection | M2 | M4 | G1–G2 | Repository + Terraform table | Integration tests (moto) + real smoke |
| 11 | Authentication and authorization assessment | M2 | M4 | G1, G5 | **Decision: anonymous owner token** (HttpOnly cookie, hashed). Cognito deferred to P2 | Ownership test over every route; cookie flags test |
| 12 | MCP connection assessment | M4 | M3 | G0 | **Decision: not applicable to the product runtime.** No user-facing MCP use case. Optional for developer agents (e.g. AWS documentation MCP) at each member's discretion, read-only. Reconsider in P2 if the cookbook integrates external tools | Recorded in CHANGELOG |
| 13 | External API and AWS service integration | M3 (Transcribe, Bedrock), M4 (S3, SQS, DDB infra, IAM) | M2 | G1–G3 | Adapters + smoke + real E2E | `aws_smoke.py` PASS; G3 real run |
| 14 | Testing and QA | M4 | All | Every gate | CI, E2E, failure cases | CI green; TESTING.md §4 table with evidence |
| 15 | Debugging and root cause analysis | Module owner | M4 | Continuous | Issues with RCA notes; postmortems for incidents | Each bug fix PR links an RCA + regression test |
| 16 | Security audit and hardening | M4 | All | G5 | SECURITY.md risk table verified | Every row has test evidence |
| 17 | Code review and refactoring | All (cross-review) | M4 | Every PR, G5 | Reviews; scoped refactors only | PR template checklist; no unowned-path diffs |
| 18 | Deployment and production setup | M4 | All | G6 | **Decision: local Compose demo with real AWS**; cloud path documented | DEPLOYMENT release checklist |
| 19 | Production monitoring and maintenance | M4 | M3 | G5–G6 | **MVP level:** health endpoints, JSON logs, DLQ inspection, budget alerts, metrics.json. CloudWatch dashboards/tracing deferred | Demo pre-flight checklist |
| 20 | Final production audit | M4 | All | G6 | Verdict READY / READY WITH WARNINGS / NOT READY with evidence | PLANNING_DELIVERABLE §12 checklist fully evidenced |

Non-applicable or reduced items (12, 18, 19) are **reconsidered** when a public deployment or P2 accounts are planned.

## 5. System design concept classification (Part 8)

Legend: **MVP** = implement now · **H** = hardening before production · **F** = future scalability · **N/A** = not applicable (with reason).

### Backend and distributed systems
| Concept | Class | Decision |
|---|---|---|
| Rate limiting | MVP | Per-owner job creation and request limits (in-process); DynamoDB-backed counters → H |
| Caching | MVP (artifacts) | Checkpointed stage artifacts and embedding cache; HTTP caching not needed (`no-store` on job status) |
| Load balancing | F | Single local host; ALB in the cloud path |
| Reverse proxy | MVP | Caddy (same origin, security headers) |
| API gateway | N/A | FastAPI + Caddy suffice; no multi-service routing |
| CI/CD | MVP (CI) / F (CD) | GitHub Actions CI; no automated deploy for a local demo |
| Docker | MVP | Compose for api, worker, caddy |
| Kubernetes | N/A | Unjustified for the workload; Fargate in the future |
| Service discovery | N/A | Compose DNS is enough |
| Circuit breakers | H | Bedrock failure-rate breaker in the worker after the baseline shows the need; retries + DLQ cover the MVP |
| Timeouts | MVP | All external calls (SECURITY #15) |
| Retries | MVP | Bounded at every layer |
| Exponential backoff | MVP | botocore adaptive + jittered stage retries |
| Idempotency | MVP | Conditional writes, leases, checkpoints |
| Message queues | MVP | SQS |
| Pub/Sub | N/A | One consumer type; no fan-out need |
| Event-driven architecture | MVP (light) | Queue-driven worker; no event bus |
| Distributed transactions | N/A | DynamoDB TransactWrite within one table covers the need |
| Saga patterns | N/A | Single-owner pipeline with checkpoints; no cross-service compensation |
| Dead-letter queues | MVP | maxReceiveCount 3 |
| Cron jobs | MVP (manual) | `purge_expired.py` run manually or by a scheduled task; EventBridge schedule → F |
| WebSockets | N/A | Polling suffices (PDF p.14) |
| Long polling | MVP | SQS long polling (20 s); the UI uses short polling (2 s) |
| Server-Sent Events | F | Could replace polling for live event timelines (P1 enhancement) |

### Database engineering
| Concept | Class | Decision |
|---|---|---|
| Indexing | MVP | GSI1 (owner listing) |
| Query optimization | MVP | Key-based access only; no Scans |
| N+1 queries | MVP | Recipe + evidence are returned in one response; versions listed with a projection |
| Connection pooling | MVP | Reuse boto3 clients per process (botocore pools) |
| Read replicas | N/A | DynamoDB is managed |
| Sharding / partitioning | N/A | Partition key = job ID already distributes |
| Replication / leader election | N/A | Managed service |
| CAP theorem | MVP (awareness) | Strongly consistent reads where needed; the GSI is eventually consistent (documented) |
| Eventual consistency | MVP | The GSI listing may lag < 1 s |
| Optimistic locking | MVP | Recipe versions |
| Pessimistic locking | N/A | Not needed |
| Distributed locks | MVP (lease) | Job lease via conditional update; no separate lock service |
| Race conditions | MVP | Tests in SECURITY #18 |
| Deadlocks | N/A | No locks are held across resources |

### Performance and reliability
| Concept | Class | Decision |
|---|---|---|
| Memory leaks | MVP | Per-job temp dirs cleaned; the worker processes one job at a time; container memory limit |
| Garbage collection | N/A | Default CPython |
| Thread safety | MVP | Boto3 clients per thread for vision concurrency; no shared mutable state |
| Backpressure | MVP | SQS + worker concurrency + per-owner active-job cap |
| Autoscaling | F | Worker scaling on queue depth (Fargate) |
| Horizontal scaling | MVP (manual) | `--scale worker=N` is safe thanks to leases |
| Vertical scaling | N/A | Local |
| CDN | F | CloudFront in the cloud path |
| Cache invalidation | N/A | No HTTP caches; immutable artifacts |
| Feature flags | MVP | Enhancement flags in settings |
| Health checks | MVP | `/healthz` |
| Readiness probes | MVP | `/readyz` |
| Liveness probes | MVP | Compose healthcheck |
| Monitoring | MVP (basic) | Logs + metrics.json + DLQ script |
| Logging | MVP | Structured JSON, redacted |
| Distributed tracing | F | OpenTelemetry when deployed |
| Metrics | MVP (per job) / H (CloudWatch) | n/a |
| Alerts | MVP (budget) / H (DLQ, throttles) | n/a |
| SLOs / SLIs / error budgets | F | Define after the baseline and a public deployment |

### Security
| Concept | Class | Decision |
|---|---|---|
| Secrets management | MVP | SSO profiles, no keys in files; SSM in the cloud path |
| IAM | MVP | Least-privilege roles |
| OAuth | F | Cognito (P2) |
| JWT rotation | N/A | No JWTs in the MVP (opaque owner token) |
| TLS | MVP (AWS calls) / F (public HTTPS) | Local HTTP on localhost; Caddy auto-TLS in the cloud |
| Encryption at rest | MVP | SSE-S3, DynamoDB default, SQS SSE |
| Encryption in transit | MVP | TLS-only bucket policy; boto3 HTTPS |
| WAF / DDoS protection | F | When public |
| CORS | MVP | Same origin; strict S3 CORS |
| CSRF | MVP | SameSite=Strict + Origin check |
| SQL injection | N/A | No SQL; DynamoDB placeholders |
| XSS | MVP | React escaping; no `dangerouslySetInnerHTML`; CSP |
| SSRF | MVP | The server fetches only its own presigned URLs; no user-supplied URLs |
| Database migrations / schema versioning | MVP (light) | `entity` + `schemaVersion` on read; contract semver |

### Deployment and operations
| Concept | Class | Decision |
|---|---|---|
| Disaster recovery / backups | H | DynamoDB PITR on; S3 retention by design (user data is deletable by policy) |
| Failover / multi-region | N/A | Premature |
| Chaos engineering | H (light) | Worker-kill test in E2E |
| Cost optimization | MVP | [COST_MODEL.md](COST_MODEL.md) controls |
| Cold starts | N/A | Long-running containers |
| Latency / throughput / P99 | MVP (measure) | Stage latency in metrics; API p95 under local load at G5 |
| DNS | F | Cloud path |
| HTTP/2 / HTTP/3 | F | Caddy supports them once on TLS |
| gRPC | N/A | No service-to-service RPC |
| Webhooks | N/A | Transcribe is polled; EventBridge notification → F |
| API versioning | MVP | `/api/v1` |
| Semantic versioning | MVP | Contract semver; app tags `v0.x` |
| Infrastructure as Code / Terraform | MVP | `infra/terraform` (justified: 4 members need identical resources and clean teardown) |
| Helm | N/A | No Kubernetes |
| Build caching | MVP | Docker layer cache, npm/uv caches in CI |
| Dependency management | MVP | Lockfiles + audits |
| Production incidents / postmortems | MVP (template) | §7 template |

## 6. Git and integration playbook (Deliverable 10)

### 6.1 Branch policy
| Branch | Purpose | Who merges | Rules |
|---|---|---|---|
| `main` | Integrated, demo-ready | **M4 only**, from `develop` at gates | Never push directly; tag `g{n}` at each gate |
| `develop` | Integration branch | M4 (or the owner after review if M4 is unavailable) | All feature PRs target `develop`; CI must be green |
| `contract/<topic>` | Contract changes | M4 after the required approvals | Only branch type allowed to touch contract paths |
| `feature/frontend-<topic>` | M1 work | via PR | Only M1-owned paths |
| `feature/backend-<topic>` | M2 work | via PR | Only M2-owned paths |
| `feature/ai-<topic>` | M3 work | via PR | Only M3-owned paths |
| `feature/infrastructure-<topic>` | M4 work | via PR (reviewed by one other member) | Only M4-owned paths |
| `fix/<area>-<topic>` | Bug fixes | via PR | Same ownership rules |

**Before prescribing commands, check the actual repo state:**
```bash
git ls-remote --heads https://github.com/Swizknife/Winter-hack   # verify which branches exist; never overwrite
```

### 6.2 First commit (M4, at G0; the repo was verified empty on 2026-12-18)
```bash
cd winter-hack
git init -b main
git add .gitignore .env.example README.md AGENTS.md CLAUDE.md CHANGELOG.md PLANNING_DELIVERABLE.md TEAM_INTEGRATION_PLAYBOOK.md docs prompts handoffs
git commit -m "docs: add ANDAAZ SE planning blueprint and shared contracts"
git remote add origin https://github.com/Swizknife/Winter-hack.git
git ls-remote --heads origin          # must be empty; if not, STOP and audit
git push -u origin main
git switch -c develop && git push -u origin develop
```

### 6.3 Daily member workflow
```bash
git switch develop && git pull --ff-only
git switch -c feature/backend-presigned-upload
# ... small commits ...
git commit -m "feat(backend): presigned upload URL for POST /jobs"
git fetch origin && git rebase origin/develop      # keep the branch current; never rebase shared branches
uv run pytest backend/tests -q                      # or npm test — paste output in the PR
git push -u origin feature/backend-presigned-upload
gh pr create --base develop --fill --template pull_request_template.md
```

### 6.4 Commit convention
Conventional Commits with the area scope: `feat(frontend|backend|ai|infra|contracts|eval): …`, `fix(...)`, `test(...)`, `docs(...)`, `chore(...)`, `refactor(...)` (refactor only within owned paths and only with a stated reason).

### 6.5 Pull request template (`.github/pull_request_template.md`, M4)
```markdown
## What & why
## Member / module
- [ ] M1 Frontend  - [ ] M2 Backend  - [ ] M3 AI  - [ ] M4 Infra
## Ownership
- [ ] Only files in my owned paths are changed (CI ownership check green)
- [ ] No contract change (or this is a `contract/*` PR with approvals from: …)
## Contracts used
(list models/endpoints/stages this PR depends on; contract version)
## Tests
- Commands run:
- Output (paste summary, not "tests pass"):
## Evidence
(screenshots for UI; eval report link for pipeline/prompt/model changes)
## Security & privacy
- [ ] No secrets, URLs or user content in code/logs/fixtures
- [ ] New env vars requested from M4 and documented in ENVIRONMENT.md
## Integration notes
(what other members need to do, if anything)
```

### 6.6 Merge conflict handling
1. Conflicts in **your owned files**: resolve locally after `git rebase origin/develop`, then re-run your tests.
2. Conflicts in **shared files** (`CHANGELOG.md`, `TEAM_INTEGRATION_PLAYBOOK.md` status rows): keep both entries; each member edits only their own rows.
3. Conflicts in **another member's files**: you should not have touched them. Revert your change to that path and request the change from the owner.
4. Conflicts in **generated files** (`openapi.json`, `schema.ts`): never hand-merge. Regenerate from the merged sources.

### 6.7 Final integration sequence (Part 16)
Executed by M4 on `develop`, step by step, with tests after each step. The full commands are in [TEAM_INTEGRATION_PLAYBOOK.md §6](../TEAM_INTEGRATION_PLAYBOOK.md#6-final-integration-runbook).

1. Inspect all four member branches (`git log --oneline origin/develop..origin/feature/*`).
2. Review diffs (`git diff --stat origin/develop...<branch>`).
3. Validate ownership boundaries (`python scripts/check_ownership.py --branch <branch>`).
4. Review shared contracts (no drift: OpenAPI + TS + fixtures).
5. Run module-specific tests on each branch.
6. Merge the backend and schema foundations (M2).
7. Integrate AI processing (M3).
8. Integrate background workers and AWS services (M4).
9. Integrate frontend APIs (M1).
10. Configure the deployment (Compose demo).
11. Run full application tests (unit + integration + E2E fixture).
12. Resolve integration failures (owner fixes on their branch; re-merge).
13. Run security checks.
14. Perform final acceptance testing (real-AWS E2E + checklist) → merge `develop` into `main`, tag `v1.0.0`.

**Never merge untested work because an agent says it is complete.** The integrator re-runs the tests and records the output.

## 7. Postmortem template (`docs/postmortems/YYYY-MM-DD-<slug>.md`)
```markdown
# Postmortem: <title>
- Date / duration / severity:
- Impact (who/what; no personal data):
- Timeline:
- Root cause (5 whys):
- What went well / badly:
- Action items (owner, due gate):
- Regression test added: <path>
```
