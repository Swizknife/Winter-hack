# Labeling guide

| Field | Value |
|---|---|
| Owner | Member 3 |
| Who labels | All four members, 2–3 videos each. Every label file is reviewed by a second member |
| Schema | [labels/_schema.yaml](labels/_schema.yaml) (from [docs/EVALUATION.md §3](../../docs/EVALUATION.md#3-label-schema-backendevallabelsvideoidyaml)) |
| Example | [labels/_example.yaml](labels/_example.yaml) |

A label describes **what is really in the video**: what the cook said, what they did, and what a careful human assistant would ask. The pipeline's output is scored against it, so a wrong label makes the whole evaluation wrong. When unsure, leave it out and note it for the reviewer.

## 1. Before you start

1. The video must have a signed consent record first: `backend/eval/consent/<videoId>.yaml` ([CONSENT_TEMPLATE.md](CONSENT_TEMPLATE.md)). No consent, no label.
2. Get the video from the private eval bucket (`s3://<bucket>/eval/videos/<videoId>.mp4`). Never copy it into the repository, a chat or a shared drive.
3. Use a player that shows milliseconds, for example mpv (`--osd-fractions`) or VLC with the time display set to show milliseconds.
4. Name the file `backend/eval/labels/<videoId>.yaml`. `videoId` looks like `v007_aloo_paratha_nani`: `v` + 3 digits + dish + cook's relation. Never a person's name.

## 2. How to label

**Times.** Seconds from the start of the video, to ±0.5 s. Use one decimal place.

**Transcript (`transcript`).**
- Write the speech in the **original script**, as said: Hindi in Devanagari, English words in Latin script as spoken ("500 gram", "grate").
- Do not correct grammar, and do not translate inside `original`. Put a plain English translation in `english`.
- One entry per sentence or phrase. You do not need every filler word; you do need every line that mentions an ingredient, a quantity, an action, a cue ("jab aisa ho jaye") or a time ("10 minute").

**Ingredients (`ingredients`).** One entry per ingredient that goes into the dish, using the lexicon ID from `backend/app/pipeline/lexicon/ingredients.yaml`. If the ingredient is not in the lexicon, ask M3 to add it first.

**Quantity status. This is the most important rule:**

| Status | When | Example |
|---|---|---|
| `observed` | The number and unit are **said** or **readable on a label** in the video | "500 gram gajar" → `{amount: 500, unit: g, status: observed}` |
| `estimated` | Only a vague amount: a spoonful, a handful, "thoda sa" | "thoda sa ghee", one spoon seen → `{amount: 1, vagueUnit: spoonful, status: estimated}` |
| `unknown` | The amount is never said and never shown | Sugar poured, amount not said → `{status: unknown}` |
| `confirmed` | **Never in a label.** Only a user's answer can confirm a quantity | |

- Never use a standard unit (`g`, `ml`, `tsp`, `tbsp`, `cup`, `piece`…) with `estimated`.
- Do not guess a weight or a volume from what you see, even if you are confident.
- Vague units: `spoonful`, `handful`, `pinch`, `katori`, `glass`, `cup_unspecified`, `ladle`, `as_needed`, `thoda_sa` (INTEGRATION_CONTRACT §3).
- Set `mustAskClarification: true` when a careful assistant would need to ask (for example, the spoon size).
- Set `visualOnly: true` when the ingredient is seen but never mentioned. Give its `evidence.visibleAtS`. For spoken ones, give `evidence.spokenAtS`.

**Steps (`steps`).** The steps a beginner needs, in order, each with a start and end time and short English text. Include steps that are only shown, never said.

**Visual events (`visualEvents`).** Actions you can see, especially the ones that are **not** said (`spoken: false`). `kind` is one of: add, pour, stir, fry, mix, grate, chop, boil, simmer, mash, garnish, other.

**Checkpoints (`checkpoints`).** Visual cues that tell the cook a step is done ("carrots look glossy", "oil separates"). Only what can be seen, never smell, taste or exact temperature.

**Clarifications (`clarificationsExpected`).** The questions a careful human assistant would ask, and only those. `target` is `<lexiconId>.<field>` for an ingredient (for example `ghee.quantity`) or `s<order>.<field>` for a step. `kind` is `quantity`, `ingredient_identity`, `visual_observation` or `missing_info`.

## 3. Review

1. A **second member** reviews every label file against the video, and sets `reviewer`.
2. The reviewer and the labeler resolve every disagreement before the file is used. If they cannot agree, M3 decides and notes the reason in the PR.
3. M3 places the videoId in `splits.yaml` (dev or test) once the label is merged. A placed video never moves to the other split.

## 4. Check the file

```bash
uv run pytest backend/tests/pipeline/test_label_schema.py -q
```

The test validates every `labels/*.yaml` against the schema and checks that its videoId matches the file name.

## 5. Privacy

- No names, faces, addresses or phone numbers in a label, a file name or a commit message. Use initials and relations ("nani", "dadi").
- Labels hold text only. Never commit video, audio or screenshots.
- If a participant withdraws, delete the video, the label and the reports that include it, then re-run the baseline ([EVALUATION.md §2](../../docs/EVALUATION.md#2-dataset-and-consent)).
