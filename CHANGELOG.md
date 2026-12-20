# CHANGELOG.md — Architectural Changes and Decisions

Every change to architecture, contracts, models or significant decisions is logged here. Use this format:
**Original decision → Limitation → Alternative → Impact → Approval.**
Newest entries go at the top. Each entry author adds their own entry, and M4 reviews.

---

## [Unreleased] — Planning baseline (2026-12-18)

### D-0. Planning decisions confirmed by the user
- The four members work in parallel and integrate at the end, governed by `TEAM_INTEGRATION_PLAYBOOK.md`.
- **Accuracy comes before cost.** The strongest suitable models are used, with dedicated evaluation models (see `docs/MODEL_STRATEGY.md`, `docs/EVALUATION.md`).
- No calendar deadline. The plan is gate-based.
- MVP auth: anonymous owner token. Cognito is deferred to P2.
- Deployment: local Docker Compose demo using real AWS services. Cloud hosting is future work.
- Status: **approved by the user**. Team sign-off at G0.

### C-1. SQLite locally → DynamoDB API everywhere
- **Original (PDF p.3):** a single-process worker or local task queue plus SQLite for development.
- **Limitation:** two persistence implementations (SQLite and DynamoDB) drift. Conditional writes and transactions behave differently, so bugs show up only at integration.
- **Alternative:** the DynamoDB API everywhere. Tests use `moto` (in-process). The demo uses real DynamoDB on-demand. `QUEUE_MODE=local` stays available for tests and fixture demos.
- **Impact:** one repository implementation (M2). Terraform creates the table (M4). No SQLite code.
- **Approval required:** M2, M4. Status: proposed, approved at G0.

### C-2. API mounted under `/api/v1`
- **Original (PDF p.14):** `/jobs`, `/jobs/{id}/…`.
- **Limitation:** no version prefix, and it conflicts with frontend routes under same-origin serving.
- **Alternative:** the same paths under `/api/v1`.
- **Impact:** frontend base URL `VITE_API_BASE=/api/v1`. Paths are otherwise unchanged.
- **Approval required:** M1, M2. Status: proposed, approved at G0.

### C-3. Added endpoints (no PDF endpoint removed or changed)
- **Original:** the 7 endpoints on PDF p.14.
- **Limitation:** the PDF itself requires an anonymous owner session, a cookbook/drafts list, retry and cancel (PDF p.11), video seeking with private media (PDF p.12) and version management (PDF p.12). None of these has an endpoint.
- **Alternative:** add `POST /sessions`, `GET /jobs`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/cancel`, `GET /jobs/{id}/media`, `GET /jobs/{id}/recipe/versions`, `/healthz`, `/readyz`.
- **Impact:** M2 implements them, and M1 consumes them through generated types.
- **Approval required:** M1, M2. Status: proposed, approved at G0.

### C-4. PDF export rendered by the browser
- **Original (PDF p.14):** `GET /jobs/{id}/export` returns "Final PDF or JSON".
- **Limitation:** server-side Python PDF libraries shape Devanagari conjuncts poorly or need heavy native dependencies, and the cook's original words must render correctly.
- **Alternative:** the server exports **JSON and Markdown**. PDF comes from the frontend print view `/recipes/:id/print` via the browser's "Save as PDF", which renders Devanagari correctly.
- **Impact:** no PDF dependency in the backend. M1 builds the print stylesheet.
- **Approval required:** M1, M2. Status: proposed, approved at G0.

### C-5. `stageProgress` added to Job
- **Original (PDF p.5):** the state machine shows "TRANSCRIBING / EXTRACTING" in parallel.
- **Limitation:** a single `status` value cannot represent two concurrent stages, and the UI needs real stage updates (PDF p.11).
- **Alternative:** `status` stays sequential (`TRANSCRIBING → EXTRACTING → …`), and `stageProgress` (a map of stage → state) reports the concurrent sub-stages.
- **Impact:** a contract field (M2). The worker updates it (M4). The timeline renders it (M1).
- **Approval required:** M1, M2, M4. Status: proposed, approved at G0.

### C-6. Model selection (accuracy-first)
- **Original (PDF p.4, p.15):** "an enabled image-capable model and a tool-capable text model", with smaller models for extraction.
- **Limitation:** the user prioritized accuracy over cost.
- **Alternative:** Claude Opus 5.5 for all LLM roles, Claude Fable 5.2 as an optional escalation tier, Nova Multimodal Embeddings for runtime similarity, and Cohere Embed v4 plus two judges for evaluation (`docs/MODEL_STRATEGY.md`).
- **Impact:** higher cost per video (about $2.45 estimated, see `docs/COST_MODEL.md`), capped by budgets. Smaller models can be A/B tested after the baseline.
- **Approval required:** M3, M4. Status: approved by the user. Model IDs to be recorded at G1.

### C-8. Contract follow-ups found while building the API (proposed by M2, 2026-12-20)
- **Original:** INTEGRATION_CONTRACT §4/§5 and API.md §2.2, §2.3, §2.11 as written.
- **Limitation:** four places where the contract and API.md disagree or cannot both hold (details: `backend/m2-work.md` O16–O19):
  1. A user-entered confirmed quantity needs a clarification record, but `Clarification.evidenceIds` requires ≥ 1 id, and a user-added ingredient has no evidence.
  2. `reorder_steps` necessarily breaks invariant 3 ("startS does not decrease").
  3. API.md §2.3 reverts QUEUED → UPLOADED after a failed enqueue; `ALLOWED` has no such pair.
  4. `CreateJobRequest.contentType` is a `Literal`, so an unsupported type is 400, while API.md §2.2 says 422 `unsupported_codec`.
- **Alternative (proposed):** (1) allow `evidenceIds: []` for user-created clarifications; (2) apply invariant 3's time order only to pipeline versions; (3) add `QUEUED → UPLOADED` to `ALLOWED`, documented as enqueue compensation; (4) change API.md §2.2 to 400.
- **Impact:** until approved the API refuses (1) with 422, skips the time-order check after (2), uses a narrow repository method for (3), and returns 400 for (4). No shared model changed.
- **Approval required:** M1, M3, M4 (contract process §11). Status: proposed.

### C-7. No model-level `strict=True` on contract models (proposed by M2, 2026-12-18)
- **Original (INTEGRATION_CONTRACT 1.0.0-draft §1, §5; M2 prompt §7.1):** `ContractModel` sets `strict=True`.
- **Limitation:** in Pydantic v2, strict mode rejects enum strings in `model_validate(dict)` (`Input should be an instance of ...`). Only `model_validate_json` accepts them. That breaks FastAPI request bodies, loading M3's JSON fixtures with `json.load`, and reading DynamoDB items. Verified on pydantic installed by `uv sync` (2026-12-18).
- **Alternative:** keep `extra="forbid"` and the camelCase aliases; drop model-level strict; use strict scalar types (`Num`, `Count`, `Flag`, `Seconds`, `Confidence`) on numeric and bool fields so strings are never coerced to numbers or booleans.
- **Impact:** wire format unchanged. Enum fields accept their string values from dicts. Consumers (M1 types, M3 fixtures, M4 worker) are unaffected apart from no longer hitting the strict-mode error.
- **Approval required:** M1, M3, M4 at G0 sign-off (contract §12). Status: approved by the user (acting as M2); other members pending.

### M3 implementation notes (2026-12-19, by M3; review by M4 pending)
- **Saved model answers.** *Original (AI_PIPELINE §2):* a stage writes only its finished artifact. *Limitation:* the worker runs a failed stage again from the start, so one timeout on the last window paid for all the others twice. *Alternative:* each answer is stored when it arrives, in `jobs/{id}/artifacts/model_answers/`. *Impact:* retries are cheaper. The new objects are deleted with the other artifacts of a job, and no contract changes.
- **P-3, model client.** All three clients are built and tested without AWS. `converse` needs no extra package and reaches every model, so M3 recommends `MODEL_CLIENT=converse`. Open until `test_model_spike.py` has run on real AWS.
- **`CALIBRATION` is a yes/no switch** (`true`), as in `Settings`, not `isotonic`.

### Pending decisions (to be logged when made)
| ID | Decision | Owner | Due |
|---|---|---|---|
| P-1 | Member ↔ GitHub handle mapping | Project lead | Before G0 |
| P-2 | Final region (us-east-1 vs ap-south-1) and exact model IDs | M4 | G1 |
| P-3 | Model client: Strands `structured_output_model` vs Anthropic Mantle `messages.parse()` vs Converse (forced-tool-choice behaviour on Opus 5.5) | M3 | G1 |
| P-4 | Branch protection available on the GitHub plan? | M4 | G0 |
| P-5 | Retention default (30 days proposed) | Team | G5 |
| P-6 | Metric targets (after the baseline) | M3 + team | G3 |
| P-7 | Secondary judge model (non-Claude, availability) | M3 | G3 |
