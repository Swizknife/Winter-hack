# Golden fixtures: gajar ka halwa

Owner: Member 3. Spec: [INTEGRATION_CONTRACT.md §10](../../../docs/INTEGRATION_CONTRACT.md#10-golden-fixtures-owner-m3-due-at-g0). Contract version 1.0.0-draft.

All of this is **made up** for development and tests. Every image in `frames/` says "FIXTURE" and must never be shown as real evidence.

## Story (normalized-media timeline, duration 136.4 s)

| Time | Speech (`textOriginal`) | Shown | In the recipe |
|---|---|---|---|
| 00:05 | पहले 500 gram गाजर लो और grate कर लो | carrots grated | carrots 500 g `observed` (i-01) |
| 00:18 | थोड़ा सा घी डाल दो (18.2–19.6 s) | spoon over the pan (`f-018500`) | ghee `estimated` 1 spoonful + open blocking clarification `c-01` (i-02) |
| 00:40 | दस minute तक चलाते रहो | stirring | step 2 `statedDuration: "दस minute"` |
| 00:56 | देखो अब रंग बदलने लगा है | carrots look glossy (`f-056500`) | visual checkpoint |
| 01:11 | *(silence)* | **milk poured** (`f-071000`–`f-073000`) | milk `unknown`, step 3 `provenance: visual` (i-03) |
| 01:32 | अब इसे पकने दो जब तक सूख न जाए (01:19) | mixture thick (`f-092000`) | visual checkpoint |
| 01:35 | अब चीनी डालो | sugar added | sugar `unknown` (i-04) |
| 01:50 | थोड़ी इलाइची पाउडर डालो | pinch of powder | cardamom `estimated` pinch (i-05); ASR spelling fixed in `textCorrected` only |

## Files

| File | What it is |
|---|---|
| `job_*.json` | One `Job` per status, plus `job_failed_retryable.json` (transcription failed) |
| `transcript.json` | The `transcribe` stage artifact: 12 utterances, no translations yet |
| `frames.json` | 39 frames (coarse every 6 s, plus scene, motion and dense samples) |
| `observations.json` | 10 visual observations |
| `evidence_bundle.json` | Full `EvidenceBundle` (transcript with translations, 29 evidence items, 12 aligned events) |
| `recipe_v1.json` | Pipeline output, `NEEDS_REVIEW` |
| `answers_c01_tbsp.json` | `AnswersRequest` choosing "Tablespoon" for `c-01` |
| `recipe_v2.json` | After the answer: ghee `confirmed` 1 tbsp, `parentVersion: 1`, `createdBy: user` |
| `transcribe_raw.json` | Amazon Transcribe output **shape** for `FakeTranscriber`. Constructed, not recorded: replace it with a recorded response after the G1 spike |
| `vision_responses/w-0*.json` | `VisionWindowOutput` per window for `FakeVision` |
| `frames/*.jpg` | 768×432 placeholders marked FIXTURE |

## Checks

```bash
uv run pytest backend/tests/pipeline/test_fixture_semantics.py -q   # M3: the story above holds
uv run pytest backend/tests/contracts/test_fixtures_valid.py -q     # M2: every file loads into its model
```

Fixture changes must keep M1's MSW mocks and M2's tests green. Announce them on the playbook status board.
