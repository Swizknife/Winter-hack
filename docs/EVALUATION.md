# EVALUATION.md — Evaluation Models, Metrics and Gates

| Field | Value |
|---|---|
| Owner | Member 3 (harness, metrics, judges) |
| CI wiring | Member 4 |
| Labelers | **All four members** (2–3 videos each; cross-reviewed) |
| Code | `backend/eval/**` |
| Principle | Measure a baseline first, then set targets. Never tune on the test split. Never grade the system with the model that produced it |

---

## 1. What we evaluate and why

Trust is the product (PDF p.2). The evaluation answers four questions:
1. **Faithfulness:** is every claim backed by real evidence? (citation validity, support rate, hallucination rate, unsupported-exact rate)
2. **Coverage:** did we capture the ingredients, steps and visual-only actions? (ingredient recall, step coverage, visual-event recall)
3. **Precision of language:** did we keep the cook's words and translate them correctly? (WER/CER, chrF++, semantic similarity, voice preservation)
4. **Right questions:** did we ask when needed, and only when needed? (clarification precision and recall, burden)

## 2. Dataset and consent

| Item | Rule |
|---|---|
| Size | Start with **5–10** consented videos (30 s – 5 min). Grow to about 20 |
| Diversity | At least 3 dishes, at least 2 cooks, mixes of Hindi-only and Hinglish, at least 1 noisy kitchen, at least 1 with long silent actions, at least 1 with a visible packaged label |
| Recording | Each member records 2–3 videos with family or friends who sign the consent form |
| Consent record | `backend/eval/consent/<videoId>.yaml`: `{videoId, consentVersion, signedBy (initials only), date, scope: "evaluation only, no training, no publication", withdrawal contact}`. No faces or names in the repo |
| Storage | Videos in `s3://<bucket>/eval/videos/<videoId>.mp4` or `.mov` (private). **Never in git.** The repo holds only labels and consent metadata |
| Split | `dev` (about 60 %) for tuning prompts, thresholds, weights and calibration; `test` (about 40 %) only for gate reports. The split is fixed in `backend/eval/splits.yaml` |
| Withdrawal | Delete the video, its labels and its reports, and on every computer that ran a live evaluation the recordings: `backend/eval/fixtures/eval_cache/<videoId>/` and `eval_cache/embeddings/`. Re-run the baseline |

## 3. Label schema (`backend/eval/labels/<videoId>.yaml`)

```yaml
videoId: v003_gajar_halwa_dadi
durationS: 184.2
dish: gajar ka halwa
transcript:                 # reference segments (by a fluent Hindi speaker)
  - {startS: 18.2, endS: 19.6, original: "थोड़ा सा घी डाल दो", english: "Add a little ghee"}
ingredients:
  - lexiconId: carrot
    expectedQuantity: {amount: 500, unit: g, status: observed}
    evidence: {spokenAtS: 5.1}
  - lexiconId: ghee
    expectedQuantity: {vagueUnit: spoonful, amount: 1, status: estimated}
    mustAskClarification: true
  - lexiconId: milk
    expectedQuantity: {status: unknown}
    visualOnly: true
    evidence: {visibleAtS: 71.0}
steps:
  - {order: 1, startS: 3.0, endS: 12.0, text: "Grate the carrots"}
  - {order: 2, startS: 18.0, endS: 40.0, text: "Heat ghee and sauté the carrots until glossy"}
visualEvents:
  - {atS: 71.0, kind: pour, object: milk, spoken: false}
checkpoints:
  - {atS: 75.0, text: "carrots look glossy"}
clarificationsExpected:
  - {target: ghee.quantity, kind: quantity}
labeler: M2
reviewer: M3
```

**Labeling guide** (`backend/eval/LABELING_GUIDE.md`, M3):
- Transcribe the speech in the original script.
- Mark times to ±0.5 s using a player with millisecond display.
- Mark a quantity `observed` **only** if it is said or visible on a label.
- Mark visual-only events.
- List the clarifications a careful human assistant would ask.
- A second member reviews every label file. Disagreements are resolved before the file is used.

## 4. Metrics

| Area | Metric | Definition | Method / library |
|---|---|---|---|
| ASR | **WER, CER** | On reference segments, after normalization (Unicode NFC, Devanagari nukta/chandrabindu normalization, punctuation stripped, romanized tokens transliterated with `indic-transliteration`) | `jiwer` |
| ASR | **Cooking-term recall** | Fraction of reference lexicon terms correctly present in the (corrected) transcript | lexicon match |
| Translation | **chrF++** | `translation_en` vs reference English | `sacrebleu` |
| Translation | **Semantic similarity** | cosine(`EVAL_EMBEDDING_MODEL_ID`(hyp), (ref)), averaged | Cohere Embed v4 |
| Ingredients | **Precision / Recall / F1** | Matching order: (1) same lexicon ID; (2) eval-embedding cosine ≥ τ_ing (τ calibrated on dev so that human-judged matches have precision ≥ 0.95); (3) primary judge tie-break for borderline cases (τ − 0.05 to τ) | custom |
| Quantities | **Status accuracy + confusion matrix** | Predicted vs expected status on matched ingredients | deterministic |
| Quantities | **Amount accuracy** | For matched observed or confirmed items: exact amount and unit | deterministic |
| Quantities | **Unsupported-exact rate** | (#quantities with a standard unit whose status is `observed` with no supporting number in the cited evidence, or `estimated` with a standard unit) / (#quantities). **Must be 0** | deterministic (re-runs the validator independently) |
| Steps | **Semantic step coverage** | Hungarian matching of predicted to reference steps on eval-embedding cosine. Coverage = matched (cos ≥ τ_step) / reference steps | Cohere Embed v4 + scipy |
| Steps | **Order correctness** | Kendall τ between the predicted order of matched steps and the reference order | scipy |
| Steps | **Temporal IoU, start MAE** | Over matched steps | deterministic |
| Alignment | **Accuracy within ±2 s, MAE** | For labeled visual events and spoken additions: predicted evidence time vs label | deterministic |
| Visual | **Visual-only event recall** | Labeled unspoken events present with `provenance: visual` | deterministic |
| Visual | **Checkpoint precision** | Predicted checkpoints judged correct (judge + human spot check of 20 %) | judge |
| Evidence | **Citation validity** | Cited IDs exist and their times are in range. **Must be 100 %** | deterministic |
| Evidence | **Citation-support rate** | Fraction of claims whose cited evidence supports them, from an NLI-style judge prompt (separate from the runtime verifier prompt, run by the eval judge) | judge |
| Evidence | **Hallucination rate** | Claims judged `insufficient` or `contradicted` / all claims | judge |
| Clarifications | **Precision / recall** | Against `clarificationsExpected` (matched by target and kind) | deterministic |
| Clarifications | **Burden** | Questions per recipe. Tracked, with no target before the baseline | deterministic |
| Holistic | **Faithfulness, completeness, beginner clarity, voice preservation** (1–5) | `JudgeScores` from both judges. Reported per judge, their mean, and inter-judge agreement | judges |
| Operations | **Latency per stage, end-to-end; cost per video; calls; tokens** | From `artifacts/metrics.json` and response `usage`. Cost uses the prices in [COST_MODEL.md](COST_MODEL.md) | deterministic |

## 5. Judges and their calibration

- **Primary judge:** `JUDGE_MODEL_ID` (Claude Opus 5.5, effort high). **Secondary judge:** `JUDGE_SECONDARY_MODEL_ID` (a non-Claude Bedrock model; availability to verify).
- **Rubrics:** `backend/eval/judges/rubrics/*.md`. Each score level has an anchored description and an example. The judge sees the reference label, the predicted recipe and the evidence excerpts. It **never** sees which config produced the output (blind A/B).
- **Calibration before trust:**
  1. Two members independently score 30 items (sampled from dev) on the same rubric.
  2. Compute human–human agreement and judge–human agreement, using Cohen's κ for categorical items and weighted κ for 1–5 scores.
  3. The judge is trusted for a metric only if judge–human κ ≥ 0.7 **and** it is not worse than human–human κ minus 0.1. Otherwise, refine the rubric (in dev only) and repeat. A metric whose judge cannot be calibrated is reported as "human-only".
- **Commands**, after a live baseline run on dev:
  ```
  python -m backend.eval.judges.calibrate sheet                  # 30 items to score, one copy per member
  python -m backend.eval.judges.calibrate table a.csv b.csv      # the κ table
  ```
  The sheet quotes the videos, so it is written to the recordings folder, which git ignores. Only the table belongs in the reports.
- **Disagreement routing:** if the two judges differ by 2 or more points on any holistic score, or by verdict on a claim, the item goes into `reports/<run>/human_review.csv`.
- **Bias controls:** the eval embedder differs from the runtime embedder. Using a non-Claude secondary judge limits bias from a single model family. Option order and position are randomized in pairwise comparisons.

## 6. Harness, A/B configs and gates

```
backend/eval/
  run_eval.py            # python -m backend.eval.run_eval --config baseline --split dev
  harness.py             # metrics of one run, comparison of two, guardrails
  live.py                # the real pipeline and judges on real AWS, with the money limit
  recordings.py          # what was paid for, read back by a replay
  cost.py                # python -m backend.eval.cost metrics.json
  fit_calibration.py     # the curve behind CALIBRATION (MODEL_STRATEGY §4 row 9)
  configs/*.yaml         # baseline.yaml, and one file per enhancement that names only what differs
  metrics/*.py           # asr.py, translation.py, ingredients.py, quantities.py, steps.py, alignment.py, evidence.py, clarifications.py, ops.py
  judges/{judge.py, calibrate.py, rubrics/}
  labels/*.yaml  consent/*.yaml  splits.yaml
  reports/<date>_<gitsha>_<config>.{json,md}   # committed (no content beyond metrics + item ids)
  baseline.json          # the accepted baseline for regression comparison: an accepted report, copied by hand
```

**Modes:**
- `--mode replay` (default): uses recorded model responses (`fixtures/eval_cache/`). Deterministic and free. The recordings quote the videos, so **git ignores them** and they exist only on the computer that ran the live evaluation. CI can therefore only replay the synthetic sample (`--split fixture`), which checks the harness and the guardrails, not the models. The test suite does that now; the separate CI job is still a comment in `ci.yml` (M4.7).
- `--mode live`: real AWS. Run manually. Refuses to start if the estimated cost exceeds `EVAL_BUDGET_USD`, and stops if actual spend crosses it. Everything that was paid for counts, failed runs and retries too, and is recorded at once, so the next run goes on from there. Every video needs its consent record.
  - `--no-judges` measures without the judges (cheaper, no holistic scores).
  - `--fresh` pays again for what is recorded already.
  - Judges and embeddings always go over Converse or `InvokeModel`, whatever `MODEL_CLIENT` says.
- `--compare CONFIG` runs a second config on the same videos and reports the change from it.

**Before the first live run:** AWS credentials, `.env` with `PIPELINE_MODE=aws`, the model IDs of the pipeline and the eval-only ones, FFmpeg, the videos in the bucket, and a label and a consent file per video. Then, in this order: the spike (`test_model_spike.py`), the smoke test on one clip (`test_aws_smoke.py`), and the baseline on dev.

**A/B protocol:**
1. Run both configs on **dev** with the same inputs.
2. Report per-metric deltas with bootstrap 95 % confidence intervals (1,000 resamples over videos).
3. Adopt the change if the headline metrics improve (or stay neutral while cost drops) and no guardrail regresses.
4. Confirm on **test** once per gate. Never iterate on test.

**Headline metrics:** ingredient F1, semantic step coverage, alignment accuracy within ±2 s, clarification F1, faithfulness (judge mean).

**Guardrails (hard gates, every run):**
- unsupported-exact rate = **0**
- citation validity = **100 %**
- pipeline errors = 0 on the eval set

**Regression gate:**
- A PR that changes `pipeline/prompts/**`, `pipeline/schemas/**`, model config or alignment weights must attach a dev-split live report.
- No headline metric may drop more than its tolerance compared with `baseline.json`. Tolerances are set after the baseline: initially 2 percentage points for rates and 0.2 for judge means.
- CI enforces the guardrails on the replay eval.

**Targets:** none until the first baseline exists (PDF p.15). After the baseline, M3 proposes targets in [CHANGELOG.md](../CHANGELOG.md) and all members approve them.

## 7. Cost of evaluation

- The live eval cost is estimated before running: videos × (pipeline cost per video + judge calls + embeddings). See [COST_MODEL.md §4](COST_MODEL.md#4-evaluation-cost).
- The default `EVAL_BUDGET_USD` is 25 per run. Results are cached by (video, config hash, prompt version), so re-running unchanged configs costs nothing.
- The prices are the planning prices of [COST_MODEL.md](COST_MODEL.md), so the limit works on an estimate. The AWS bill has the last word.

## 8. Deliverables per gate

| Gate | Evaluation deliverable |
|---|---|
| G0 | Label schema, labeling guide, consent template, `splits.yaml` skeleton |
| G1 | At least 5 labeled, cross-reviewed videos. Metrics code with unit tests on synthetic labels |
| G3 | **First baseline report** (dev + test), judge calibration report (κ table) |
| G5 | A/B reports for every enhancement kept or removed. Updated baseline |
| G6 | Final test-split report attached to the release audit |
