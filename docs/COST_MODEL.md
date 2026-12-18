# COST_MODEL.md — Infrastructure and AI Cost Model

| Field | Value |
|---|---|
| Owner | Member 4 (with M3 for model usage) |
| Region | us-east-1 (provisional) |
| Priority | **Accuracy before cost** (user decision). Costs are tracked and capped, not minimized at the expense of quality |
| Price status | Prices checked on 2026-12-18. **Prices marked "verify" come from third-party aggregators or were not confirmed on the official AWS page** and must be confirmed in the AWS Pricing Calculator before relying on them |

---

## 1. Unit prices

| Item | Price used | Status | Source |
|---|---|---|---|
| Amazon Transcribe batch | **$0.024 / min** (tier 1) for planning. The AWS page example also shows $0.006/min for some batch use | **verify**: sources conflict | [AWS Transcribe pricing](https://aws.amazon.com/transcribe/pricing/) |
| Claude Opus 5.5 on Bedrock: input / output | **$4.40 / $22.00 per 1M tokens** (US regional endpoint). Global endpoint listed at $4.00 / $20.00 | **verify** (aggregators; matches Anthropic list price $4/$20) | [AWS blog](https://aws.amazon.com/blogs/machine-learning/claude-opus-5-5-is-now-available-on-aws/), [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) |
| Claude Opus 5.5 cached input read | ~$0.20–0.22 / 1M | **verify** | same |
| Claude Fable 5.2 (escalation only) | Anthropic list price $8 / $40 per 1M. Bedrock price **verify** | **verify** | Bedrock pricing |
| Nova Multimodal Embeddings | ~$0.135 per 1M text tokens; ~$0.0001 per image | **verify** (aggregators) | [Nova pricing](https://aws.amazon.com/nova/pricing) |
| Cohere Embed v4 (eval only) | n/a | **verify** | Bedrock pricing |
| S3 Standard storage | ~$0.023 / GB-month | verify (long-standing list price) | S3 pricing |
| SQS | First 1M requests/month free | verify | SQS pricing |
| DynamoDB on-demand | ~$0.625 per 1M write units / ~$0.125 per 1M read units | verify | DynamoDB pricing |

## 2. Per-video usage model (3-minute Hinglish video)

| Component | Formula | Estimate |
|---|---|---|
| Transcribe | 3 min × $0.024 | **$0.072** |
| Frames | After filtering: about 90–150 frames at 768 px. **Image tokens ≈ (w × h) / 750** → 768×432 ≈ 440 tokens/frame | n/a |
| Vision calls | ~20 windows × (8 frames × 440 + ~1,500 prompt/lexicon/utterance tokens) ≈ 5,000 input tokens per call; ~800 output tokens. With two-pass on half the windows and self-consistency on ~3 windows (×2 extra) → ~36 calls | 36 × 5,000 = 180k in; 36 × 800 = 29k out → 0.18 × $4.40 + 0.029 × $22 = **$1.43** |
| Thinking tokens | Adaptive thinking is billed as output. Assume +50 % output on vision, synthesis and verification at `high` effort | Included below as a 1.5× output multiplier → **+$0.32** on vision |
| Speech normalization | ~6k in, ~4k out | 0.006 × 4.4 + 0.004 × 22 = **$0.11** |
| Synthesis (+1 repair 30 % of the time) | ~25k in, ~6k out (×1.3) | (0.025 × 4.4 + 0.006 × 22) × 1.3 = **$0.31** |
| Verifier | ~20k in, ~4k out | 0.02 × 4.4 + 0.004 × 22 = **$0.18** |
| Embeddings (Nova) | ~150 images + ~200 texts | **< $0.02** |
| S3 | ~250 MB per job × 30 days retention | **~$0.006** |
| SQS / DynamoDB | Tens of requests | **< $0.001** |
| **Total per video (estimate)** | n/a | **≈ $2.45** (planning range $1.50–$4.00 depending on length, windows and escalation) |

With **escalation to Fable 5.2** enabled on about 20 % of vision windows: add about **+$0.60–$1.00** per video (verify the Bedrock price first).

Actual cost per job is computed from the `usage` recorded in `artifacts/metrics.json`, and the eval harness reports it per video. Replace these estimates with measured values after the first baseline.

## 3. Cost controls (implemented)

| Control | Where | Default |
|---|---|---|
| Duration cap | API validation | 30–300 s |
| File-size cap | API validation | 100 MB |
| Frame cap + blur/dup filters | Pipeline | 240 frames per job |
| Model-call caps | `CallBudget` | 40 vision, 8 text calls |
| Output-token cap | Per call | 16,000 |
| Self-consistency only on ambiguous windows | Pipeline | k=3 |
| Escalation off by default | Config | `ESCALATION_ENABLED=false` |
| Checkpoint caching (no repeat calls on retry) | Worker + stages | Always |
| Embedding cache per job | Pipeline | Always |
| Prompt caching of stable prefixes | Pipeline (Hardening) | Measure `cache_read_input_tokens` |
| Per-owner rate limits | API | 10 jobs/hour, 2 active |
| AWS Budgets alerts | Terraform | 50/80/100 % of the monthly budget (team sets the amount; suggested $100 for development) |

## 4. Evaluation cost

- Live eval on 10 videos: 10 × ~$2.45 (pipeline) + judges (2 judges × ~10 claims-batches × ~$0.10) + eval embeddings (< $0.05) ≈ **$27–30** per full live run → `EVAL_BUDGET_USD=25` covers about 8 videos. Raise it deliberately for a full test-split run.
- A/B runs on dev only (about 6 videos) ≈ $15–20 per config. Caching by (video, config hash, prompt version) avoids paying again for unchanged configs.

## 5. Development budget guidance

| Activity | Approximate spend |
|---|---|
| G1 smoke tests | < $1 |
| M3 pipeline development (about 40 real runs) | ~$100 |
| Baseline + A/B evals (about 8 runs) | ~$150–200 |
| Demo rehearsals (about 10 runs) | ~$25 |
| **Total development estimate** | **~$300–350** (verify prices; adjust the budget alarm accordingly) |

## 6. Cost-reduction options after the baseline (only if metrics hold)

1. Sonnet 5.5 or Haiku 5.5 for `speech_normalize` or pass-1 vision descriptions (A/B against Opus 5.5).
2. Lower effort (`medium`) for vision pass 1.
3. Fewer dense frames per window (6 instead of 8).
4. Prompt caching for vision system prompts and the lexicon.
5. Bedrock batch inference for the eval harness (non-interactive).
