# MODEL_STRATEGY.md — Models, Outputs and Accuracy Enhancements

| Field | Value |
|---|---|
| Owner | Member 3 |
| IAM / model access | Member 4 |
| Priority decided by the user | **Accuracy before cost** |
| Verified | 2026-12-18, against the claude-api skill model table and the AWS docs listed in §7 |

---

## 1. Model selection

Every model ID is **configuration only** (environment variables in [ENVIRONMENT.md](ENVIRONMENT.md)). M4 confirms that each one is enabled in the account and region during the G1 smoke test (`aws bedrock list-foundation-models`, `aws bedrock list-inference-profiles`). Each actual ID is recorded in `.env.example` comments and [CHANGELOG.md](../CHANGELOG.md).

| Role | Env var | Model | Effort | Rationale |
|---|---|---|---|---|
| Speech normalization + translation | `SPEECH_MODEL_ID` | **Claude Opus 5.5** | `medium` | Strong on Hinglish and Devanagari. One batched call per job |
| Visual analysis (describe + classify) | `VISION_MODEL_ID` | **Claude Opus 5.5** | `high` | Highest-accuracy vision in the default tier. Ordered multi-image input |
| Recipe synthesis | `AGENT_MODEL_ID` | **Claude Opus 5.5** | `high` (raise to `xhigh` only if the A/B eval shows a gain) | Grounded synthesis with citations |
| Blind claim verifier | `VERIFIER_MODEL_ID` | **Claude Opus 5.5**, fresh context | `high` | Independent check that sees only claim and evidence |
| Escalation (off by default) | `ESCALATION_MODEL_ID`, `ESCALATION_ENABLED=false` | **Claude Fable 5.2** (on `bedrock-runtime` only, with the `global.` / `us.` prefix) | `high` | Most capable model. Used only for ambiguous windows and failed verification, and **enabled only if the A/B eval shows a measurable gain** |
| Runtime semantic and cross-modal similarity | `EMBEDDING_MODEL_ID` | **Amazon Nova Multimodal Embeddings** (`amazon.nova-2-multimodal-embeddings-v1:0`) | n/a | One embedding space for text and images (frame ↔ utterance), text in about 200 languages, GA in us-east-1 |
| Eval semantic similarity | `EVAL_EMBEDDING_MODEL_ID` | **Cohere Embed v4** (`cohere.embed-v4:0`) | n/a | **Deliberately different** from the runtime embedder, so the system is not graded by the model that produced it |
| Eval primary judge | `JUDGE_MODEL_ID` | **Claude Opus 5.5** | `high` | Rubric scoring. Trusted only after human agreement κ ≥ 0.7 |
| Eval secondary judge | `JUDGE_SECONDARY_MODEL_ID` | A non-Claude Bedrock model enabled in the account (candidates: Amazon Nova Premier or Pro; **availability to verify**) | n/a | Exposes bias from a single model family. Disagreement → human review |
| ASR | `TRANSCRIBE_VOCABULARY_NAME` | **Amazon Transcribe** batch, hi-IN + en-IN language identification, custom vocabulary | n/a | Hindi custom vocabularies are supported. A Hindi custom language model exists but **cannot be combined with multi-language identification**, so it is future work |

**Why not cheaper models now?** The user chose accuracy first. After the baseline, the eval harness can A/B Sonnet 5.5 or Haiku 5.5 for speech normalization or vision to cut cost. A swap happens only if the headline metrics stay within tolerance (see [COST_MODEL.md](COST_MODEL.md)).

## 2. API integration rules (verify in the G1 spike)

Facts from the claude-api skill (current API behaviour). These must be tested in `backend/tests/pipeline/test_model_spike.py` (`@aws` marker):

| Fact | Consequence |
|---|---|
| Opus 5.5 / Fable 5.2: **forced `tool_choice` (`any` / `tool`) returns 400** | If Strands' `structured_output_model` forces a tool call, it fails. **Fallback:** implement `TextModel` with the Anthropic SDK's `AnthropicBedrockMantle` client and `messages.parse()` / `output_config.format` (JSON schema structured outputs), or Bedrock Converse native structured output. Whichever works is recorded in CHANGELOG. The Strands `Agent` stays the default if the spike passes |
| Opus 5.5: **thinking cannot be disabled**; `effort` is the control (default `medium`) | Always set `effort` explicitly per role (table above) |
| **`temperature` / `top_p` / `top_k` are rejected** | Self-consistency uses independent repeated calls (variation comes from adaptive thinking), not sampling parameters |
| **Assistant prefill is not supported** | Use structured outputs, not prefills |
| `stop_reason: "refusal"` is possible | Check `stop_reason` before reading content. On Bedrock, use the SDK's client-side refusal-fallback middleware (fallback model: `claude-opus-4-8`) or treat it as a stage error (`processing_failed`, non-retryable for that window) and generate a clarification |
| Bedrock model ID forms | Mantle (Messages API): `anthropic.claude-opus-5-5`. Fable 5.2 is on `bedrock-runtime` only, with the `global.anthropic.` / `us.anthropic.` prefix. Converse/Strands may need an inference-profile ID. **All IDs come from configuration** |
| Long outputs | Use streaming with the SDK's final-message helper when `max_tokens` is large (> 16k), to avoid HTTP timeouts. Synthesis `max_tokens` is 16000 (non-streaming OK), verifier 8000, vision 4000 |
| Prompt caching | Put the stable system prompt and lexicon first. Vision calls share a cached prefix (Hardening: measure `cache_read_input_tokens`) |

The `TextModel` and `VisionModel` ports hide which client is used, so swapping between Strands, Mantle and Converse never touches stage code.

## 3. Exact model outputs

All are strict Pydantic models (`extra="forbid"`) in `backend/app/pipeline/schemas/`, and JSON Schema is generated from them for the structured-output request.

### 3.1 `SpeechNormalizationOutput`
```python
class Correction(BaseModel):
    from_: str = Field(alias="from"); to: str; reason: str; lexicon_id: str
class Mention(BaseModel):
    span: str                         # substring of text_original
    kind: Literal["ingredient", "quantity", "action", "cue", "time"]
    lexicon_id: str | None
    numeral_parsed: float | None      # e.g. 0.5 for "aadha"
    unit_parsed: str | None           # "g", "tbsp", "spoonful"...
class UtteranceNormalization(BaseModel):
    utterance_id: str
    text_original: str                # must equal stored text exactly
    text_corrected: str | None
    corrections: list[Correction]
    translation_en: str
    mentions: list[Mention]
class SpeechNormalizationOutput(BaseModel):
    items: list[UtteranceNormalization]
```

### 3.2 `VisionWindowOutput`
```python
class VObs(BaseModel):
    kind: ObservationKind; label: str; lexicon_id: str | None
    description: str; frame_ids: list[str]; confidence: float; uncertainty: str | None
    alternatives: list[str] = []
class VAction(BaseModel):
    verb: Literal["add", "pour", "stir", "fry", "mix", "grate", "chop", "boil", "simmer", "mash", "garnish", "other"]
    object_lexicon_id: str | None; start_frame_id: str; end_frame_id: str; description: str
class VisionWindowOutput(BaseModel):
    window_id: str
    frame_ids: list[str]              # ⊆ input
    observations: list[VObs]
    actions: list[VAction]
    textures: list[str]; colors: list[str]
    visible_labels: list[dict]        # {text, frameId}
    not_observable: list[str]         # e.g. ["exact weight", "temperature", "smell"]
```

### 3.3 `RecipeDraft`
Ingredients, steps and clarification seeds **without IDs**. Each item carries `evidence_ids` (chosen from the given IDs), a `Quantity` that follows the contract rules, `instruction_original` (quoted from evidence), and `visual_checkpoints` that cite frame IDs. Code assigns `i-`/`s-`/`c-` IDs and computes the times.

### 3.4 `ClaimVerdicts`
```python
class ClaimVerdict(BaseModel):
    claim_ref: str                    # "i-03.quantity", "s-02.instruction", "s-02.checkpoint[0]"
    verdict: Literal["supported", "contradicted", "insufficient"]
    cited_evidence_ids: list[str]
    rationale: str                    # short; stored in validation.json only
class ClaimVerdicts(BaseModel):
    verdicts: list[ClaimVerdict]
```

### 3.5 `JudgeScores` (eval only)
```python
class JudgeScores(BaseModel):
    faithfulness: int = Field(ge=1, le=5)
    completeness: int = Field(ge=1, le=5)
    beginner_clarity: int = Field(ge=1, le=5)
    voice_preservation: int = Field(ge=1, le=5)
    justifications: dict[str, str]
    cited_evidence_ids: list[str]
```

## 4. Accuracy enhancements

Each enhancement is built behind a config flag. It is kept only if the A/B eval on the **dev** split shows a gain and the test split confirms it ([EVALUATION.md §6](EVALUATION.md#6-harness-ab-configs-and-gates)).

| # | Enhancement | Flag | Mechanism | Primary metric affected |
|---|---|---|---|---|
| 1 | **Domain lexicon** | always on | `lexicon/ingredients.yaml`, about 300 entries: `{id, en, hi_deva[], romanized[], category, typical_vague_units[]}` (e.g. `ghee: [घी], [ghee, ghi]`; `elaichi: [इलायची], [elaichi, ilaichi]`; units `katori`, `chammach`, `chutki`, `paav`). It feeds the Transcribe custom vocabulary (generated by `scripts/build_vocabulary.py`; Devanagari phrases must use the allowed hi-IN character set), ASR correction, the vision candidate lists and canonicalization | Cooking-term recall, ingredient F1 |
| 2 | **Constrained ASR correction** | `ASR_CORRECTION=true` | The LLM corrects only lexicon terms. The original text is kept. Words with confidence below 0.6 are flagged | WER/CER (corrected), ingredient recall |
| 3 | **Deterministic numeral parser** | always on | Hindi and Hinglish numbers (ek, do, teen, dhai, aadha, sawa, paune, paav, "250 gram", "डेढ़") plus units. An `observed` quantity requires the parser and the LLM mention to agree | Unsupported-exact rate, amount accuracy |
| 4 | **Event-driven frame sampling** | `SAMPLING=event` (vs `coarse`) | Coarse 2 s + scene + optical-flow motion + dense ±3 s around mentions. Blur and pHash filters | Visual-event recall, alignment MAE, cost per video |
| 5 | **Multi-frame temporal strips** | `VISION_STRIP=true` | An ordered strip of up to 8 frames with timestamps per call, so the model can recognize actions | Action recall, checkpoint precision |
| 6 | **Two-pass vision** | `VISION_TWO_PASS=true` | Describe, then classify against lexicon candidates from nearby speech | Ingredient precision (fewer hallucinations) |
| 7 | **Self-consistency** | `SELF_CONSISTENCY_K=3` | Majority vote on ambiguous windows only | Ingredient precision on hard cases |
| 8 | **Cross-modal alignment score** | `ALIGN_MODE=hybrid` (vs `temporal`) | Temporal + text–text + text–image (Nova MME) + lexicon, matched with Hungarian assignment | Alignment accuracy within ±2 s, step coverage |
| 9 | **Calibrated confidence** | `CALIBRATION=isotonic` | Isotonic regression per signal, fitted on dev labels (`calibration/*.json`). Clarification thresholds use calibrated values | Clarification precision and recall |
| 10 | **Grounded synthesis + blind verifier** | always on | Citations required; per-claim NLI-style verification; one repair round | Hallucination rate, citation-support rate |
| 11 | **Escalation tier** | `ESCALATION_ENABLED` | Fable 5.2 on ambiguous windows and failed claims | All metrics on hard cases (cost tracked) |
| 12 | **Corrections feedback set** | `FEEDBACK_LOG=true` | User corrections are stored (with consent) as review data for **evaluation only, never training** | Future evaluation coverage |

## 5. Model call budget (per job, defaults)

| Limit | Default | Env var |
|---|---|---|
| Vision calls (including self-consistency) | 40 | `MAX_VISION_CALLS_PER_JOB` |
| Text LLM calls (speech, synthesis, repair, verifier) | 8 | `MAX_LLM_CALLS_PER_JOB` |
| Frames per vision call | 8 | `MAX_FRAMES_PER_CALL` |
| Output tokens per call | 16000 | `MAX_OUTPUT_TOKENS` |
| Timeout per call | 120 s | `MODEL_TIMEOUT_S` |
| Embedding calls | Batched. Counted separately, not capped beyond the frame cap | n/a |

When the budget runs out, the system degrades as described in [AI_PIPELINE.md §2.6](AI_PIPELINE.md#26-vision-analyzing-llm-with-images): the remaining items become `unknown` plus a clarification.

## 6. Safety of model use

- **Least-privilege IAM:** the worker may call `bedrock:InvokeModel` / `InvokeModelWithResponseStream` / `Converse` on the configured model and inference-profile ARNs only.
- **No tools with side effects** are given to any model. Structured output only.
- **Untrusted input:** transcript and vision text are wrapped as data, and outputs are schema-validated and then checked by code.
- **Consent:** no model call happens unless `Job.consent.given` is true. Eval videos need a separate consent record ([EVALUATION.md §2](EVALUATION.md#2-dataset-and-consent)).

## 7. Sources (checked 2026-12-18)

- Claude model table and API behaviour: claude-api skill (bundled reference, cached 2026-11-03).
- [Amazon Nova Multimodal Embeddings launch](https://aws.amazon.com/blogs/aws/amazon-nova-multimodal-embeddings-now-available-in-amazon-bedrock), [Nova embeddings user guide](https://docs.aws.amazon.com/nova/latest/nova2-userguide/embeddings.html)
- [Cohere Embed v4 on Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-embed-v4.html)
- [Transcribe supported languages](https://docs.aws.amazon.com/transcribe/latest/dg/supported-languages.html), [Language identification (batch)](https://docs.aws.amazon.com/transcribe/latest/dg/lang-id-batch.html), [CLM Hindi announcement](https://aws.amazon.com/about-aws/whats-new/2021/03/amazon-transcribe-custom-language-models-now-supports-australian-english-british-english-hindi-and-us-spanish)
- [Claude Opus 5.5 on AWS](https://aws.amazon.com/blogs/machine-learning/claude-opus-5-5-is-now-available-on-aws/)
