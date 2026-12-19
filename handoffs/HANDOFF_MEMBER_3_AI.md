# HANDOFF — Member 3: AI & Multimodal Processing

| Field | Value |
|---|---|
| Member | M3 — Staff AI Engineer & Multimodal Systems Architect |
| GitHub handle | _assigned by project lead_ |
| Agent prompt | [prompts/AGENT_PROMPT_MEMBER_3_AI.md](../prompts/AGENT_PROMPT_MEMBER_3_AI.md) |
| Contract version | INTEGRATION_CONTRACT 1.0.0 |
| Last updated | 2026-12-18 |

## A. Project introduction

ANDAAZ SE turns a short, consented Hindi or Hinglish cooking video into an editable, beginner-friendly recipe that keeps the cook's voice.

The hard part is **synchronizing what is said with what is shown**, and doing it without fabrication:
- "Thoda sa ghee daal do" at 00:18 becomes ghee `estimated` "1 spoonful — size unconfirmed", plus a clarification question with options tsp, tbsp, another amount, or keep approximate.
- Milk poured on screen but never mentioned becomes a `provenance: visual` step.

**Flow:**
1. The API (M2) queues the job.
2. The worker (M4) claims it and calls **your stages** in order: `normalize → transcribe ∥ frames_coarse → frames_dense → speech_normalize → vision → align → synthesize → validate`.
3. Each stage writes an immutable artifact to S3.
4. `validate` writes Recipe v1 through M2's repository, with status NEEDS_REVIEW or READY.
5. The user answers clarifications, and M2 creates the new versions.

**Your responsibility:**
- every model output and every evidence ID, along with the guarantee that **no unsupported exact quantity or fabricated evidence survives**;
- the **evaluation suite** that proves accuracy.

## B. Repository setup

- **Repository:** `https://github.com/Swizknife/Winter-hack`.
- **Software:** Python 3.12, uv, FFmpeg ≥ 6 (with libx264) and ffprobe, AWS CLI v2 with an SSO profile for role `andaaz-worker`, plus `andaaz-eval` for live eval. Optional: Docker.
- **Setup:**
```bash
git clone https://github.com/Swizknife/Winter-hack.git && cd Winter-hack
git switch develop && git pull --ff-only
uv sync --all-extras                       # includes eval extras (jiwer, sacrebleu, indic-transliteration)
ffmpeg -version | head -1                  # expect: ffmpeg version 6.x or later
cp .env.example .env                       # PIPELINE_MODE=fixture for offline work
uv run pytest backend/tests/pipeline -q    # fixture mode; no AWS needed
```
- **Branch:** create `feature/ai-<topic>` from `develop`.

## C. Module ownership

| Category | Paths |
|---|---|
| Owns | `backend/app/pipeline/**`, `backend/eval/**`, `contracts/fixtures/**`, `backend/tests/pipeline/**`, `scripts/build_vocabulary.py`, `docs/AI_PIPELINE.md`, `docs/MODEL_STRATEGY.md`, `docs/EVALUATION.md` |
| May read | Everything |
| Must not modify | `backend/app/{contracts,api,services,repositories,auth,export,workers,adapters,core}/**`, `frontend/**`, `infra/**`, CI, Docker, other `scripts/**` |
| Shared, requires approval | Contract models (request via M2's `contract/*` PR), `CHANGELOG.md`, your playbook row, `backend/eval/labels/**` (contributed by all members, reviewed by you) |

## D. Technical specification

- **Technologies:**
  - Media and vision: FFmpeg/ffprobe, OpenCV (headless), imagehash, Pillow, numpy, scipy (`linear_sum_assignment`), scikit-learn (isotonic regression), rapidfuzz, pyyaml.
  - AWS clients: boto3 via M4's client factory.
  - Bedrock clients: Strands Agents (`Agent` + `BedrockModel`), **or** `anthropic[bedrock]` `AnthropicBedrockMantle`, **or** Bedrock Converse. The choice is made by the G1 spike.
  - Eval: jiwer, sacrebleu, indic-transliteration.
- **Models** (from [MODEL_STRATEGY.md](../docs/MODEL_STRATEGY.md)):

  | Role | Model |
  |---|---|
  | Speech, vision, synthesis, verifier | Claude Opus 5.5 |
  | Escalation (off by default) | Claude Fable 5.2 |
  | Runtime embeddings | Nova Multimodal Embeddings |
  | Eval embeddings | Cohere Embed v4 |
  | Eval judges | Claude Opus 5.5 + a non-Claude secondary |
  | ASR | Amazon Transcribe (hi-IN + en-IN, custom vocabulary) |

- **Architecture:**
```
backend/app/pipeline/
  stages.py                 # STAGES list, run_<stage> functions
  errors.py                 # StageError
  budget.py                 # CallBudget
  media/{probe,normalize,frames,quality}.py
  speech/{transcribe,parse,normalize,numerals}.py
  vision/{windows,analyze,consistency}.py
  embeddings/{nova,cache}.py
  alignment/{score,assign,weights.json}
  calibration/{isotonic.py, models/*.json}
  agents/{text_model.py, synthesize.py, verify.py}
  validation/{rules.py, resolve.py, clarifications.py}
  lexicon/{ingredients.yaml, loader.py}
  schemas/{speech,vision,draft,verdicts,judge}.py
  prompts/v1/{speech_normalize,vision_describe,vision_classify,synthesize,verify,repair}.md
  fakes/{transcriber,vision,text_model,embedder}.py
backend/eval/
  run_eval.py · configs/*.yaml · metrics/{asr,translation,ingredients,quantities,steps,alignment,evidence,clarifications,ops}.py
  judges/{rubric.md,judge.py,calibrate.py} · labels/*.yaml · splits.yaml · LABELING_GUIDE.md · CONSENT_TEMPLATE.md · reports/
```
- **API dependencies:** none produced. The API serves your artifacts (recipe, evidence bundle, frames).
- **Database dependencies:** `JobRepository.put_recipe_version` (M2) only.
- **Shared schemas:** [INTEGRATION_CONTRACT §5](../docs/INTEGRATION_CONTRACT.md). You own the model I/O schemas listed in [MODEL_STRATEGY §3](../docs/MODEL_STRATEGY.md).
- **Seams:**

  | Seam | Direction |
  |---|---|
  | `STAGES` + `StageContext`/`StageResult` | You → M4 |
  | Fixtures | You → M1, M2, M4 |
  | `JobRepository` | M2 → you |
  | `ObjectStore`, `Settings`, logger, boto3 clients | M4 → you |

## E. Environment configuration

- **Variable names only** (see [ENVIRONMENT.md](../docs/ENVIRONMENT.md)):
  - Mode and models: `PIPELINE_MODE`, `MODEL_CLIENT`, `SPEECH_MODEL_ID`, `VISION_MODEL_ID`, `AGENT_MODEL_ID`, `VERIFIER_MODEL_ID`, `ESCALATION_MODEL_ID`, `ESCALATION_ENABLED`, `EMBEDDING_MODEL_ID`, `MODEL_EFFORT_SPEECH`, `MODEL_EFFORT_VISION`, `MODEL_EFFORT_SYNTHESIS`, `MODEL_EFFORT_VERIFIER`
  - Transcribe: `TRANSCRIBE_VOCABULARY_NAME`, `TRANSCRIBE_TIMEOUT_S`
  - Budgets: `SELF_CONSISTENCY_K`, `MAX_VISION_CALLS_PER_JOB`, `MAX_FRAMES_PER_CALL`, `MAX_FRAMES_TOTAL`, `MAX_LLM_CALLS_PER_JOB`, `MAX_OUTPUT_TOKENS`, `MODEL_TIMEOUT_S`, `VISION_CONCURRENCY`
  - Flags: `ASR_CORRECTION`, `SAMPLING`, `VISION_STRIP`, `VISION_TWO_PASS`, `ALIGN_MODE`, `CALIBRATION`, `FEEDBACK_LOG`
  - Eval: `JUDGE_MODEL_ID`, `JUDGE_SECONDARY_MODEL_ID`, `EVAL_EMBEDDING_MODEL_ID`, `EVAL_BUDGET_USD`
- **Credentials:** run `aws configure sso` with the profile M4 provides. Model access must be enabled in the Bedrock console for every configured ID (M4 verifies at G1).
- **Verify:**
```bash
aws sts get-caller-identity --profile andaaz-dev
aws bedrock list-inference-profiles --region us-east-1 --profile andaaz-dev --query "inferenceProfileSummaries[].inferenceProfileId"
uv run pytest backend/tests/pipeline -m aws -k spike -q
```

## F. Development milestones

### M3.1 — Golden fixtures and label schema (G0)
- **Objective:** give every member realistic data on day one.
- **Tasks:**
  - Hand-write `contracts/fixtures/gajar_ka_halwa/*`, the full list in [INTEGRATION_CONTRACT §10](../docs/INTEGRATION_CONTRACT.md).
  - Write the label YAML schema, `LABELING_GUIDE.md` and `CONSENT_TEMPLATE.md`.
- **Dependencies:** M2's models (draft in parallel and iterate together).
- **Expected files:** `contracts/fixtures/gajar_ka_halwa/**`, `backend/eval/{LABELING_GUIDE.md,CONSENT_TEMPLATE.md,labels/_schema.yaml}`.
- **Tests:** M2's `test_fixtures_valid.py` passes. Your own `test_fixture_semantics.py` checks that:
  - every evidence ID cited exists;
  - ghee is `estimated` with clarification `c-01`;
  - the milk step is `visual`.
- **Completion criteria:** fixtures merged and signed off by all four members.

### M3.2 — Model spike (G1)
- **Objective:** decide the model client and confirm the model IDs.
- **Tasks:** write `test_model_spike.py` (marker `@aws`), covering:
  - structured output via Strands, Mantle `messages.parse()` or Converse;
  - 8 image blocks;
  - `effort`;
  - no sampling params;
  - refusal handling;
  - Nova MME text and image embeddings.
- **Dependencies:** M4 smoke PASS and model access enabled.
- **Expected files:** `backend/tests/pipeline/test_model_spike.py`, `pipeline/agents/text_model.py` (first version).
- **Tests:** the spike itself.
- **Completion criteria:** the `MODEL_CLIENT` decision and the exact model IDs are recorded in CHANGELOG.

### M3.3 — Media normalization and frames (Phase 1–2)
- **Objective:** produce one canonical timeline and high-quality frames.
- **Tasks:**
  - Implement `normalize`, `frames_coarse` and `frames_dense`: PTS via showinfo, scene and motion candidates, blur and dedupe filtering, caps.
  - Generate the test media with ffmpeg inside the tests, including a **variable-frame-rate** clip.
- **Expected files:** `pipeline/media/**`, the stage functions, `tests/pipeline/media/**`.
- **Tests:**
  - Frame IDs match the decoded PTS (±1 frame).
  - Blurry and duplicate frames are removed.
  - The no-audio flag is set when there is no audio track.
  - The normalized file plays (ffprobe check).
- **Completion criteria:** `frames.json` is produced for a real 3-minute clip within the frame caps.

### M3.4 — Speech (Phase 2)
- **Objective:** timestamped Hindi and Hinglish speech with the original text preserved.
- **Tasks:**
  - Write the lexicon (≥150 entries) and `build_vocabulary.py`.
  - Implement `transcribe`: language ID, vocabulary, polling, parsing and utterance grouping.
  - Implement `numerals.py`.
  - Implement `speech_normalize`: constrained correction, translation, mentions, post-checks.
- **Expected files:** `pipeline/speech/**`, `pipeline/lexicon/**`, `scripts/build_vocabulary.py`.
- **Tests:**
  - Utterance grouping.
  - Punctuation offsets (none invented).
  - Low-confidence flags.
  - Numeral table (ek, dhai, dedh, sawa, paav, "250 gram").
  - Byte-identical `textOriginal` echo.
  - A correction without a lexicon entry is rejected.
- **Completion criteria:** a real Hinglish clip yields `transcript.json` with correct timestamps when spot-checked against the audio.

### M3.5 — Vision (Phase 2–3)
- **Objective:** grounded, timestamped visual evidence.
- **Tasks:**
  - Build windows, with widening and visual-only candidates.
  - Feed ordered frame strips.
  - Implement two-pass vision and self-consistency.
  - Run under `CallBudget` with concurrency.
  - Check that `frameIds` are a subset of the input.
  - Assign observation IDs.
- **Expected files:** `pipeline/vision/**`, `prompts/v1/vision_*.md`, `schemas/vision.py`.
- **Tests:**
  - Window construction.
  - Budget exhaustion produces `not_analyzed`.
  - Unknown frame IDs are rejected.
  - A refusal results in `not_analyzed`.
  - A self-consistency vote without a majority produces a clarification.
- **Completion criteria:** `observations.json` exists for a real clip, and the milk pour is captured as a visual-only candidate.

### M3.6 — Alignment and evidence (Phase 3)
- **Objective:** one evidence bundle that links speech and visuals.
- **Tasks:**
  - Compute Nova MME embeddings, with a cache.
  - Implement the hybrid score and Hungarian assignment.
  - Create visual-only and spoken-only events.
  - Assign evidence IDs.
  - Write `evidence_bundle.json`.
- **Expected files:** `pipeline/embeddings/**`, `pipeline/alignment/**`.
- **Tests:**
  - Score components.
  - A score below 0.35 is unmatched.
  - Assignment is deterministic.
  - The cache is hit on rerun.
- **Completion criteria:** alignment eval within ±2 s accuracy is reported on the dev split.

### M3.7 — Synthesis and validation (Phase 3, G3)
- **Objective:** Recipe v1 with zero unsupported exact quantities.
- **Tasks:**
  - Build the `RecipeDraft` synthesis.
  - Post-process in code: IDs, times, ordering.
  - Validate with deterministic rules plus the blind verifier.
  - Apply the resolution policy.
  - Allow at most 1 repair round.
  - Generate clarifications from templates.
  - Write Recipe v1 via `put_recipe_version`.
  - Return the `final_status`.
- **Expected files:** `pipeline/agents/**`, `pipeline/validation/**`, `prompts/v1/{synthesize,verify,repair}.md`.
- **Tests:**
  - "Estimated 1 tbsp" is impossible.
  - A spoken "2 chammach" with no size becomes `estimated` plus a clarification.
  - An unsupported `observed` is downgraded.
  - A contradiction produces a blocking clarification.
  - The repair round is bounded.
  - The **injection test** passes.
  - A full fixture run equals `recipe_v1.json` semantically.
- **Completion criteria:** a real gajar ka halwa video reaches NEEDS_REVIEW with the ghee clarification (G3).

### M3.8 — Evaluation suite and baseline (Phase 2–3, G3)
- **Objective:** measurable accuracy.
- **Tasks:**
  - Build the harness, the metrics, the judges and κ calibration.
  - Support replay and live modes.
  - Coordinate labeling: each member labels 2–3 videos, cross-reviewed.
  - Produce the baseline report on dev and test.
- **Expected files:** `backend/eval/**`.
- **Tests:**
  - Metric unit tests on synthetic labels.
  - The replay guardrail run (in CI).
- **Completion criteria:**
  - The baseline report is committed.
  - Guardrails hold: unsupported-exact = 0, citation validity = 100 %.
  - The judge κ table is committed.

### M3.9 — Accuracy enhancements via A/B (Phase 3–5)
- **Objective:** keep only enhancements that are proven to help.
- **Tasks:** for each flag, run A/B on dev, confirm on test, then keep or drop it. Candidates:
  - ASR correction
  - event sampling
  - strip
  - two-pass
  - self-consistency k
  - hybrid align
  - isotonic calibration
  - escalation to Fable 5.2
  - effort levels
- **Expected files:** `backend/eval/configs/*.yaml`, `backend/eval/reports/*`, `calibration/models/*.json`.
- **Completion criteria:** every flag decision has a report linked from CHANGELOG.

### M3.10 — Hardening (Phase 5–6)
- **Objective:** close the remaining privacy and reliability gaps.
- **Tasks:**
  - Log only metrics.
  - Prove a consent check happens before any model call.
  - Check prompt-injection resistance.
  - Audit the cost per video.
  - Write the final test-split report.

## G. Testing instructions

```bash
uv run pytest backend/tests/pipeline -q --cov=backend/app/pipeline --cov-report=term-missing
#   expect: all pass; coverage ≥ 80% on validation/, alignment/, speech/parse.py, speech/numerals.py
uv run pytest backend/tests/pipeline -m aws -q            # needs AWS SSO; expect: spike + smoke pass
uv run python -m backend.eval.run_eval --config baseline --split dev --mode replay
#   expect: report written; guardrails: unsupported_exact_rate=0.0, citation_validity=1.0
uv run python -m backend.eval.run_eval --config baseline --split test --mode live   # budget-capped; gates only
uv run ruff check backend/app/pipeline backend/eval && uv run mypy backend/app/pipeline
```

## H. Git workflow

- **Branches:** `feature/ai-fixtures`, `-model-spike`, `-media`, `-speech`, `-vision`, `-align`, `-synthesis-validation`, `-eval`, `-enh-<flag>`.
- **Commits:** `feat(ai): add numeral parser for dhai/dedh/sawa`, `feat(eval): add step coverage via Hungarian matching`.
- **PRs:**
  - Use the template and paste the test output.
  - **Attach an eval report for any prompt, model, threshold or weight change.**
  - Never tune on the test split.
- **Shared files:** request contract changes from M2. Fixture changes must keep M1's MSW and M2's tests green, so announce them on the playbook.
- **Conflicts:** rebase. Never hand-merge generated reports; regenerate them.

## I. Integration instructions

- **With M4 (worker):**
  - Export `STAGES: list[tuple[StageName, JobStatus, Callable[[StageContext], StageResult]]]`.
  - Each stage is idempotent: it skips itself if its artifact exists.
  - Raise only `StageError`, or let throttling errors propagate.
  - `run_validate` returns `metrics["final_status"]`.
  - Provide the fakes for `PIPELINE_MODE=fixture`.
- **With M2 (API):**
  - Clarification options carry complete `Quantity` values (status `confirmed`, `clarificationId`) so the answers service can apply them directly.
  - Evidence is read from `artifacts/evidence_bundle.json`.
  - Frames live at `frames/f-xxxxxx.jpg`.
- **With M1 (UI):** the fixtures drive the mocks. Status semantics and provenance labels must match DESIGN.md.
- **Rehearsal checks:**
  - G2: the fixture pipeline runs through the worker.
  - G3: a real-AWS run, with the eval baseline, guardrails and the ghee clarification present.
  - G6: the final test-split report and the cost per video.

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
