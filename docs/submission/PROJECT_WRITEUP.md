# ANDAAZ SE

**From a grandmother's cooking video to a recipe you can trust, with evidence for every line.**

*WeMakeDevs × AWS Winter Hacks 2026  ·  Team of four: frontend (Aryan), backend (Soumya), AI pipeline (Prisha), infrastructure and integration (Anjali)*

## 1. Overview, problem and vision

> **Executive summary.** **ANDAAZ SE** turns a Hindi or Hinglish home-cooking video into an **editable, evidence-backed recipe**. It transcribes the speech, studies the frames, and **aligns what was said with what was shown**. It then writes ingredients, quantities and steps in which **every claim cites a timestamped spoken line or video frame**. Where the video does not support an exact measurement, ANDAAZ SE **does not guess. It asks the cook.** The system is a complete, tested, AWS-native application: S3, SQS, DynamoDB, IAM, Budgets, Bedrock and Transcribe, all defined in **Terraform**, with about **1,575 automated tests** across four members' code.

### The problem

In Indian homes, the most valued recipes are rarely written down. They are cooked by feel, *andaaz se*, and described in mixed Hindi and English: *“thoda sa ghee daal do, namak andaaz se.”* Families record these sessions on their phones, but a video is hard to cook from. You cannot search it, scale it or skim it. Quantities that were never said aloud stay locked in the frames: milk poured silently, sugar added off-camera, a spoon whose size you can only see.

| Existing approach | Why it fails on home-cooking video |
|---|---|
| Manual transcription | Slow; loses visual-only steps; nobody writes down what was not said. |
| Generic speech-to-text | Breaks on Hinglish code-switching and cooking terms (*elaichi*, *katori*); has no idea of the visuals. |
| Asking a chatbot to “write the recipe” | **Hallucinates exact measurements** (“1 tbsp ghee”) that nobody said or showed, so the result cannot be trusted or audited. |
| Recipe apps | Need recipes typed in; they do not preserve the original voice, language or technique. |

### Our solution and value proposition

- **Evidence first.** Every ingredient, quantity and step links to the exact utterance or frame that supports it, with its timestamp. One click jumps the video there.
- **Honest uncertainty.** Quantities carry a status: *observed*, *estimated*, *confirmed* or *unknown*. An exact unit is only allowed when the speech or an on-screen label contains the number, or the user confirms it. This is enforced in code, not left to a prompt.
- **Human in the loop.** The pipeline turns ambiguity into precise questions (*“At 00:18 the cook added a little ghee. Teaspoon, tablespoon, another amount, or keep it as one spoonful?”*). The cook's answers create a new recipe version.
- **Bilingual by design.** The original Hindi/Hinglish speech is preserved verbatim next to an English translation, and the interface works in English and Hindi.
- **Privacy by default.** Private storage, owner-scoped access, short-lived links, and a delete that removes the video and every derived file and record.

### Who it is for

| Audience | Need |
|---|---|
| Families and diaspora | Preserve a grandparent's recipes in their own words, with the technique visible. |
| Home cooks | Cook from a video without pausing it every few seconds; get honest quantities. |
| Food creators | Turn existing video libraries into structured, searchable recipe pages. |
| Cloud kitchens and caterers | Standardise home-style dishes into repeatable, auditable recipes. |

### Core objectives

| Objective | How we measure it |
|---|---|
| Trust: no unsupported exact measurement | **Unsupported-exact rate** = 0 by construction (code rule + verifier), tracked in the eval suite |
| Fidelity: keep the cook's words and technique | Original speech kept verbatim; visual-only steps kept and labelled; WER/CER and ingredient F1 in the eval suite |
| Speed: a usable draft in minutes | Asynchronous pipeline with bounded, budgeted model calls; live progress per stage |
| Privacy and cost safety | Private S3, 30-day expiry, full delete; per-job call caps, rate limits, AWS Budgets alerts |

**Why now.** Multimodal foundation models can now read frames and code-switched speech. Their weakness, confident fabrication, is exactly what makes them dangerous for recipes. ANDAAZ SE's contribution is the **engineering around the models**: deterministic IDs and timestamps, citation checks, a blind verifier and user clarification. These turn a capable but unreliable model into an output people can trust.

## 2. The solution and its features

### The user journey

![Figure 1. End-to-end workflow: browser, API, the worker's nine pipeline stages, and review.](SYSTEM_WORKFLOW.svg)

*Figure 1. End-to-end workflow: browser, API, the worker's nine pipeline stages, and review.*

| Step | What the user sees | What happens underneath [Implemented] |
|---|---|---|
| 1. Upload | Pick a clip (30 s to 5 min, MP4/MOV), confirm consent, watch the upload bar. | `POST /jobs` validates the request and returns a **presigned S3 PUT** (600 s). The browser sends the bytes **directly to S3**, so the API never streams video. |
| 2. Start | “Processing” begins immediately. | `POST /jobs/{id}/start` runs **ffprobe** on a presigned GET (10 s timeout), checks size, duration and codecs, and enqueues **exactly one SQS message** (idempotent start). |
| 3. Progress | Live stage list: preparing, listening, studying frames, connecting evidence… | The worker updates per-stage state in DynamoDB; the UI polls `GET /jobs/{id}`. |
| 4. Review | Recipe draft with evidence chips; open questions highlighted. | `GET /jobs/{id}/recipe` returns the recipe plus **only the evidence it cites**; `/media` returns short-lived video and frame URLs. |
| 5. Answer and edit | Choose *tablespoon*, rename an ingredient, edit a step, save or finalise. | `PATCH /answers` applies answers and edits to a copy, **re-runs the recipe invariants**, and writes version N+1 with an optimistic `expectedVersion` check (409 on conflict). |
| 6. Keep or delete | Cook mode, print, export; or delete. | Export to JSON/Markdown. **Delete** cancels work, removes Transcribe jobs, deletes the S3 `jobs/{id}/` prefix, and only then the DynamoDB records. |

![Figure 2. The quantity trust model, enforced in code by the validate stage.](assets/TRUST_MODEL.svg)

*Figure 2. The quantity trust model, enforced in code by the validate stage.*

### Feature highlights and why they matter

- **Evidence chips and click-to-seek.** Each claim lists its evidence IDs (`e-0014`); the review page seeks the player to that moment. A cook can verify any line in seconds.
- **Visual-only steps.** Actions nobody narrated (*milk poured at 01:11*) become steps marked `provenance: visual`, never presented as spoken.
- **Clarifications generated by code** from templates, so questions stay precise; blocking ones keep the recipe in `NEEDS_REVIEW` until answered.
- **Versioned editing and fail-safe processing.** Every save is a new immutable version; retry or cancel at any time (cancel removes derived files, keeps the upload).
- **Three AI modes, one setting.** `PIPELINE_MODE` and `MODEL_CLIENT` switch between Bedrock + Transcribe, a fully local stack (Strands Agents + Ollama, Whisper), and a recorded replay used for tests and the demo.

#### Illustrative scenarios [Illustrative]

- **Neha, 29, Bengaluru,** uploads a 3-minute clip of her *nani* making gajar ka halwa. The draft lists carrots *500 g (observed, spoken at 00:05)*, ghee as an *estimated spoonful*, milk *unknown (seen poured at 01:11)*. She answers two questions and shares a recipe her cousins can follow.

## 3. AWS cloud architecture and service integration

AWS is not an add-on here. **Storage, messaging, state, identity, cost control and every AI capability are AWS services**, and the whole stack is declared in Terraform (`infra/terraform/`). The application talks to AWS only through **boto3 adapters** created by one factory with connect/read timeouts and adaptive retries. Pointing `AWS_ENDPOINT_URL` at LocalStack runs the identical code locally and in CI.

![Figure 3. AWS architecture. Numbers are configured defaults taken from the repository.](AWS_ARCHITECTURE.svg)

*Figure 3. AWS architecture. Numbers are configured defaults taken from the repository.*

| AWS service | Role in ANDAAZ SE | How it is integrated and why it was chosen |
|---|---|---|
| **Amazon S3** | Uploads, normalised media, frames, artifacts | Private bucket, **SSE-S3**, public-access block, **TLS-only** policy, CORS for the app origin only. Browsers upload via **presigned PUT** and play via presigned GET; `jobs/` expires after **30 days**. Chosen for durability and zero-proxy uploads. |
| **Amazon SQS** + DLQ | Asynchronous job queue | One message per job start. **Visibility 900 s**, extended by the worker heartbeat; **redrive to a DLQ after 3 receives**; SQS-managed encryption; 14-day DLQ retention. Decouples slow AI work from HTTP and absorbs bursts. |
| **Amazon DynamoDB** | Jobs, recipe versions, owners, leases | **Single-table design** (PK/SK + GSI1 for per-owner listing), **on-demand** capacity, **TTL** for retention, **point-in-time recovery**. **Conditional writes** give atomic job claims, leases and version checks without a separate lock service. |
| **Amazon Bedrock** | All language and vision reasoning | **Claude Opus 5.5** via the **Converse API** for speech normalisation, vision, synthesis and a blind verifier; **Claude Fable 5.2** as opt-in escalation. Outputs validated against Pydantic schemas; every call bounded by timeout and per-job call/token budgets. |
| **Amazon Nova Multimodal Embeddings** | Speech-to-frame alignment | One embedding space for text and images, used to score which frames match which utterances. Cached per job by content hash so retries do not pay twice. |
| **Amazon Transcribe** | Hindi/Hinglish speech-to-text | Batch jobs with **multi-language identification (hi-IN + en-IN)** and a **custom cooking vocabulary** (built by `scripts/build_vocabulary.py`). Word timestamps become the recipe's time base. |
| **Strands Agents** (AWS open source) | Agent client | An alternative `MODEL_CLIENT` behind the same `TextModel` port; also drives the local Ollama mode. |
| **AWS IAM** | Least privilege | Three roles, **api, worker and eval**, each limited to the bucket prefix, table, queue, Transcribe and Bedrock actions it needs (for example, only the API can send to SQS). |
| **AWS Budgets** | Cost guard | A monthly budget with email alerts, provisioned with the stack. |

#### Deployment, scalability, security and cost

- **Deployment.** One Docker image with `api` and `worker` targets behind Caddy. Terraform provisions the AWS resources. **[Demo]** For the hackathon, the same stack runs on **LocalStack 4.12** (S3, SQS, DynamoDB) and the AI stages replay a recorded run. The IAM roles and the budget were applied to a real AWS account; the data services await account activation.
- **Scalability.** API and workers are stateless; throughput scales by adding workers on the same queue. DynamoDB on-demand and S3 scale without capacity planning. Per-owner rate limits (10 jobs/hour, 2 active) protect shared model capacity.
- **Security.** Owner sessions use an HttpOnly, SameSite-strict cookie whose **SHA-256 hash** is all the server stores. Every request checks Origin, enforces body limits and returns a uniform error envelope with no internal detail. Logs redact content and URLs. The CI security guards and **gitleaks** run on every PR.
- **Cost.** **[Estimate, from docs/COST_MODEL.md]** about **$2.45 per 3-minute video** at list prices (planning range $1.50–$4.00), dominated by vision calls. Levers: coarse frame sampling, per-job call budgets, embedding caches, checkpoint reuse on retry, 30-day expiry and on-demand billing.

## 4. Technical implementation, AI/ML and innovation

![Figure 4. Technology stack by layer [Implemented]. AWS services sit in the Intelligence, Data and Platform layers.](assets/TECH_STACK.svg)

*Figure 4. Technology stack by layer [Implemented]. AWS services sit in the Intelligence, Data and Platform layers.*

### The multimodal evidence pipeline

Nine fixed stages run in a deterministic order. There are **no open-ended agent loops**: each model call is bounded, and **IDs and timestamps are produced by code, never by a model**.

| Stage | Technique |
|---|---|
| normalize | ffmpeg to a constant-frame-rate MP4 plus FLAC audio; one timeline for speech, frames and playback. |
| transcribe | Amazon Transcribe with hi-IN/en-IN identification and a cooking vocabulary; raw JSON parsed deterministically into words and utterances. |
| frames_coarse / dense | Frames every 2 s and at scene changes (true PTS from `showinfo`), plus **Farneback optical-flow** motion peaks; blur (Laplacian variance) and pHash near-duplicate filters. |
| speech_normalize | One batched LLM call: constrained correction, English translation and ingredient mentions. The original text is never overwritten. A Hindi/Hinglish **numeral and unit parser** runs in code. |
| vision | Evidence windows of ±3 s per utterance plus motion clusters (up to 8 frames each). Pass 1 describes, pass 2 classifies against a ~300-entry lexicon; **self-consistency voting** (k=3) when calibrated confidence is below 0.6. |
| align | score = 0.4·temporal + 0.25·text similarity + 0.2·cross-modal (Nova) + 0.15·lexicon match; **Hungarian assignment** per time block, threshold 0.35. Unmatched observations become visual-only events. |
| synthesize | Structured recipe draft that may cite only the evidence IDs it was given; post-processing validates every citation. |
| validate | Deterministic invariants plus a **blind verifier** that sees each atomic claim with only its cited evidence. Unsupported claims are downgraded or removed; contradictions become blocking clarifications; at most one repair round. |

### Engineering decisions that make it trustworthy

- **Contract first.** One Pydantic package (`backend/app/contracts`) defines every model, enum, state transition and error code. The API, worker, pipeline and the generated OpenAPI/TypeScript types all derive from it, and CI fails if the published schema drifts.
- **Idempotent, checkpointed stages.** Each stage writes artifacts to S3 and records its state. A retry skips finished stages and reuses saved model answers, so a crash never repeats a paid call.
- **Exactly-once effects on an at-least-once queue.** A conditional DynamoDB claim moves `QUEUED → TRANSCRIBING` with a 300 s lease; a 60 s heartbeat renews the lease and extends SQS visibility. A second delivery finds a live lease and is dropped. A lost lease stops the job at the next stage boundary.
- **Bounded cost and failure.** Per-job caps on LLM calls, vision calls and output tokens; retries are classified (transient vs. permanent); after 3 receives the message goes to the DLQ and the job fails with a user-safe error code.
- **Untrusted input stays data.** Transcript text and model output are wrapped as data in prompts and validated against schemas, which defends against prompt injection through a video's speech.

### Quality and verification

About **1,575 automated tests** (backend, pipeline, worker, contracts, security guards and frontend) run on every pull request. They include a **full end-to-end test**: upload, API, SQS, worker, all nine stages, review, answers, export and delete, with real DynamoDB and S3 semantics through moto. An evaluation suite defines WER/CER, ingredient F1, quantity-status accuracy, an **unsupported-exact rate** and step order (Kendall τ). It uses a deliberately different embedding model (Cohere Embed v4) so the system is never graded by the model that produced it.

#### Challenges we solved

| Challenge | Resolution |
|---|---|
| No activated AWS account and no budget for one | Kept the architecture AWS-native and made the endpoint configurable: LocalStack for data services, a recorded AI replay, and a local Strands + Ollama path, with a CI job proving the LocalStack stack on every PR. |
| Four people changing one codebase in two days | Owned paths enforced by a CI ownership check, a frozen shared contract, and small reviewed PRs into `develop`. |
| Models invent precise measurements | Quantity status semantics enforced by code, a numeral parser, a blind verifier and generated clarifications. |
| Long jobs on an at-least-once queue | Leases, heartbeats, visibility extension, checkpoints and a poison-message guard. |

## 5. Impact, feasibility, scalability and roadmap

### Impact and market

Culinary knowledge in India is overwhelmingly oral and multilingual, and families already hold it in phone videos. ANDAAZ SE converts that personal archive into a durable, shareable asset **without erasing its voice**: the original words, the visual technique and an honest record of what was and was not known. The same capability serves creators, who can turn video libraries into searchable recipe pages, and kitchens, which need repeatable, auditable recipes.

### Feasibility and scale [Estimate: assumptions stated]

![Figure 5. Estimated cost per video by component [Estimate].](assets/COST_BREAKDOWN.svg)

*Figure 5. Estimated cost per video by component [Estimate].*

- **Pilot, 1,000 videos/month:** about $2.5k model and speech spend; S3 and DynamoDB in the tens of dollars; a few workers.
- **Growth, 50,000 videos/month:** workers scale horizontally on the queue, DynamoDB on-demand absorbs bursts, and coarse sampling plus caching move cost toward $1.50 per video. Festival-season spikes are buffered by SQS and bounded by rate limits.

**Deployment readiness.** The Terraform stack, IAM policies, container images, health and readiness endpoints, structured logs and CI already exist. Going live on AWS means activating an account, running `terraform apply`, and switching `PIPELINE_MODE=aws`.

### Current limitations (stated honestly)

- The demo runs on **LocalStack with a recorded AI run**. The Bedrock and Transcribe adapters are implemented and unit-tested, but have not yet run against a live AWS account.
- The recorded run is one sample dish (the demo clip must be 2:17–5:00); concurrency races are tested on moto and need re-checking on real DynamoDB.
- The local Ollama mode works but is slow on CPU-only laptops (about 20 minutes for a 49-second clip in our test) and less accurate.

### Roadmap

![Figure 6. Roadmap. Only the first column is implemented today.](assets/ROADMAP.svg)

*Figure 6. Roadmap. Only the first column is implemented today.*

![Figure 7. Proposed production architecture [Proposed]; Polly and Bedrock Knowledge Bases follow on the roadmap.](assets/PRODUCTION_ARCHITECTURE.svg)

*Figure 7. Proposed production architecture [Proposed]; Polly and Bedrock Knowledge Bases follow on the roadmap.*

> **Conclusion.** ANDAAZ SE shows that generative AI can be made **trustworthy for a task where errors are personal**. It does so not by asking the model to be careful, but by building a system in which **every claim must cite evidence, every exact number must be supported, and every doubt becomes a question for a human**. Built on S3, SQS, DynamoDB, Bedrock, Transcribe and IAM, and defined entirely in Terraform, it is ready to move from a laptop demo to production AWS with one `terraform apply`, preserving the recipes that families were never able to write down.

#### Team, contributions and AI tools

**Aryan (frontend):** React app, upload, progress, review, recipe, cook and print pages, bilingual UI.  **Soumya (backend):** FastAPI API, owner sessions, jobs, answers and versioning, export and delete, DynamoDB repositories.  **Prisha (AI pipeline):** the nine stages, Bedrock/Transcribe/Nova adapters, vision, alignment, verifier, local mode, eval suite.  **Anjali (infrastructure):** Terraform, worker runtime, Docker and LocalStack, CI and security guards, integration and end-to-end tests.

**AI tools used:** **Claude Code** (Anthropic) for code, tests, infrastructure and documentation; **OpenCode** for demo-machine setup.  **Repository:** github.com/Swizknife/Winter-hack

