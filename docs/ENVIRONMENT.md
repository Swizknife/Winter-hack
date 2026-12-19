# ENVIRONMENT.md — Environment Configuration

| Field | Value |
|---|---|
| Owner | Member 4 |
| Code | `backend/app/core/settings.py` (pydantic-settings), `.env.example`, `frontend/.env.example` |
| Rule | **Names only in git. Never real values.** `.env` is git-ignored |

---

## 1. Required software (compatible ranges; exact versions pinned after the first smoke test)

| Tool | Version | Used by |
|---|---|---|
| Git | ≥ 2.40 | All |
| Python | 3.12.x | M2, M3, M4 |
| uv (or pip + venv) | latest | Python deps |
| Node.js | 22 LTS | M1 (and OpenAPI type generation) |
| npm | ≥ 10 | M1 |
| FFmpeg + ffprobe | ≥ 6.0 (built with libx264) | M2 (probe), M3, worker image |
| Docker Desktop / Engine + Compose v2 | ≥ 24 / ≥ 2.24 (needs `!reset`/`!override`) | M4, demo |
| AWS CLI v2 | ≥ 2.15 | M3, M4 |
| Terraform | ≥ 1.7 | M4 |
| gh CLI | ≥ 2.40 | All (PRs) |

## 2. Backend / worker variables

| Name | Required | Default | Description | Owner of the value |
|---|---|---|---|---|
| `ENV` | yes | `dev` | `dev`, `demo` or `test`. Used in resource names | M4 |
| `AWS_REGION` | yes | `us-east-1` (provisional) | Region for all services | M4 |
| `AWS_PROFILE` | dev/demo | n/a | Named profile from `~/.aws/config` (never access keys in `.env`) | each member |
| `RECIPE_BUCKET` | yes | n/a | Private S3 bucket name (Terraform output) | M4 |
| `JOBS_TABLE` | yes | `andaaz-${ENV}` | DynamoDB table | M4 |
| `JOBS_QUEUE_URL` | yes (`QUEUE_MODE=sqs`) | n/a | SQS URL | M4 |
| `JOBS_DLQ_URL` | yes (`QUEUE_MODE=sqs`) | n/a | DLQ URL (inspection script) | M4 |
| `QUEUE_MODE` | yes | `sqs` | `sqs` or `local` (in-process queue for tests and fixture demos) | M4 |
| `PIPELINE_MODE` | yes | `aws` | `aws` or `fixture` (fakes replay `contracts/fixtures`) | M3 |
| `SPEECH_MODEL_ID` | aws mode | n/a | Claude Opus 5.5 Bedrock ID | M3/M4 |
| `VISION_MODEL_ID` | aws mode | n/a | Claude Opus 5.5 Bedrock ID | M3/M4 |
| `AGENT_MODEL_ID` | aws mode | n/a | Claude Opus 5.5 Bedrock ID (synthesis; name from the PDF) | M3/M4 |
| `VERIFIER_MODEL_ID` | aws mode | n/a | Claude Opus 5.5 Bedrock ID | M3/M4 |
| `ESCALATION_MODEL_ID` | no | n/a | Claude Fable 5.2 Bedrock ID (`global.`/`us.` prefix) | M3/M4 |
| `ESCALATION_ENABLED` | no | `false` | Turn on only after an A/B gain | M3 |
| `EMBEDDING_MODEL_ID` | aws mode | n/a | `amazon.nova-2-multimodal-embeddings-v1:0` | M3/M4 |
| `MODEL_CLIENT` | no | `converse` | `strands`, `mantle`, `converse` or `ollama` (local AI, no AWS calls). M3 chose `converse` (model IDs need a `us.` or `global.` prefix) | M3 |
| `OLLAMA_HOST` | `MODEL_CLIENT=ollama` | `http://127.0.0.1:11434` | Ollama server; containers use `http://host.docker.internal:11434` | M3 |
| `WHISPER_MODEL` | `MODEL_CLIENT=ollama` | `small` | faster-whisper model size for speech-to-text | M3 |
| `MODEL_EFFORT_SPEECH` | no | `medium` | Effort per role | M3 |
| `MODEL_EFFORT_VISION` | no | `high` | | M3 |
| `MODEL_EFFORT_SYNTHESIS` | no | `high` | | M3 |
| `MODEL_EFFORT_VERIFIER` | no | `high` | | M3 |
| `SELF_CONSISTENCY_K` | no | `3` | Votes on ambiguous windows | M3 |
| `TRANSCRIBE_VOCABULARY_NAME` | no | `andaaz-cooking-hi` | Custom vocabulary | M3 |
| `TRANSCRIBE_TIMEOUT_S` | no | `900` | Polling cap | M3 |
| `MAX_UPLOAD_MB` | yes | `100` | Server-enforced | M2 |
| `MIN_DURATION_S` | yes | `30` | | M2 |
| `MAX_DURATION_S` | yes | `300` | | M2 |
| `MAX_VISION_CALLS_PER_JOB` | yes | `40` | Budget | M3 |
| `MAX_FRAMES_PER_CALL` | yes | `8` | | M3 |
| `MAX_FRAMES_TOTAL` | no | `240` | Frame cap | M3 |
| `MAX_LLM_CALLS_PER_JOB` | yes | `8` | | M3 |
| `MAX_OUTPUT_TOKENS` | yes | `16000` | Per call | M3 |
| `MODEL_TIMEOUT_S` | yes | `120` | Per model call | M3 |
| `VISION_CONCURRENCY` | no | `3` | Parallel windows | M3 |
| `MAX_ATTEMPTS` | yes | `3` | Job retries | M4 |
| `LEASE_S` | no | `300` | Worker lease | M4 |
| `HEARTBEAT_S` | no | `60` | Lease/visibility renewal | M4 |
| `RATE_LIMIT_JOBS_PER_HOUR` | yes | `10` | Per owner | M2 |
| `MAX_ACTIVE_JOBS_PER_OWNER` | yes | `2` | | M2 |
| `RETENTION_DAYS` | yes | `30` | DynamoDB TTL + S3 lifecycle | M4 |
| `PRESIGN_TTL_S` | yes | `600` | Presigned URL lifetime | M2 |
| `APP_ORIGIN` | yes | `http://localhost:8080` (demo), `http://localhost:5173` (dev) | Origin check + S3 CORS | M4 |
| `COOKIE_SECURE` | no | `false` locally, `true` over HTTPS | | M2 |
| `LOG_LEVEL` | no | `INFO` | | M4 |
| `FEEDBACK_LOG` | no | `false` | Store corrections for evaluation (consent-gated) | M3 |
| Enhancement flags | no | see [MODEL_STRATEGY.md §4](MODEL_STRATEGY.md#4-accuracy-enhancements) | `ASR_CORRECTION`, `SAMPLING`, `VISION_STRIP`, `VISION_TWO_PASS`, `ALIGN_MODE`, `CALIBRATION` | M3 |

### Eval-only variables
| Name | Default | Description |
|---|---|---|
| `JUDGE_MODEL_ID` | n/a | Claude Opus 5.5 Bedrock ID |
| `JUDGE_SECONDARY_MODEL_ID` | n/a | Non-Claude Bedrock model (verify availability) |
| `EVAL_EMBEDDING_MODEL_ID` | `cohere.embed-v4:0` | Must differ from `EMBEDDING_MODEL_ID` (the harness refuses to run otherwise) |
| `EVAL_BUDGET_USD` | `25` | Live-eval spend cap |

## 3. Frontend variables (`frontend/.env`, Vite; **public, so never secrets**)

| Name | Default | Description |
|---|---|---|
| `VITE_API_BASE` | `/api/v1` | Same origin |
| `VITE_USE_MOCKS` | `false` | `true` → MSW serves fixtures |
| `VITE_MAX_UPLOAD_MB` | `100` | Client-side pre-check only |
| `VITE_MIN_DURATION_S` / `VITE_MAX_DURATION_S` | `30` / `300` | Client-side pre-check only |

## 4. Obtaining credentials securely

1. The AWS account admin (M4) creates an IAM Identity Center user per member, or an IAM user with MFA, with **no long-lived keys in files**.
2. Each member runs `aws configure sso` (preferred) or configures a profile, then sets `AWS_PROFILE=andaaz-dev` in `.env`.
3. Containers mount `~/.aws` read-only and receive `AWS_PROFILE`. No `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` appear in `.env` or in Compose files.
4. Verify with `aws sts get-caller-identity --profile andaaz-dev` (PDF p.4).
5. M1 needs **no** AWS credentials (fixture mode + MSW). M1 only needs them to run the full Compose demo against AWS.
6. **Never** paste credentials, presigned URLs or `.env` contents into issues, PRs, chat or AI-agent prompts.

## 5. Model access verification (M4, G1)

```bash
aws bedrock list-foundation-models --region $AWS_REGION --query "modelSummaries[?contains(modelId,'claude-opus-5-5') || contains(modelId,'nova-2-multimodal') || contains(modelId,'embed-v4')].modelId"
aws bedrock list-inference-profiles --region $AWS_REGION --query "inferenceProfileSummaries[].inferenceProfileId"
```
Record the exact IDs in `.env.example` as comments (not secrets) and in [CHANGELOG.md](../CHANGELOG.md).

## 6. Settings loading

`backend/app/core/settings.py` (M4) defines one `Settings(BaseSettings)` with every variable above, typed and validated at startup:
- In `aws` mode, the process fails fast if any required model ID is missing.
- It fails fast if `EVAL_EMBEDDING_MODEL_ID == EMBEDDING_MODEL_ID`.
- Other members **request** new variables through M4 (a PR comment or status board). They do not add `os.environ` reads in their own modules.
