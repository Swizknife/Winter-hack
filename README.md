# ANDAAZ SE

**Turn a Hindi or Hinglish home-cooking video into an editable recipe where every fact links back to the moment in the video it came from.**

📄 **[Project write-up (PDF, 5 pages)](docs/submission/PROJECT_WRITEUP.pdf)** · [Markdown version](docs/submission/PROJECT_WRITEUP.md) · [AWS architecture](docs/submission/AWS_ARCHITECTURE.svg) · [Workflow diagram](docs/submission/SYSTEM_WORKFLOW.svg)

A family cook says *"thoda sa ghee, andaaz se namak"* ("a little ghee, salt by estimate") and moves on. ANDAAZ SE watches the clip, listens to the speech, and writes a recipe with ingredients, quantities and steps. Each item carries **evidence**: the spoken line or video frame it came from. When the video doesn't settle a quantity, the app asks the user instead of guessing.

## How it works

```mermaid
flowchart LR
  U[Browser<br/>React] -->|/api| P[Caddy]
  P --> API[FastAPI API]
  API --> S3[(S3<br/>videos and artifacts)]
  API --> DDB[(DynamoDB<br/>jobs, recipes, versions)]
  API -->|enqueue| Q[SQS jobs queue<br/>+ dead-letter queue]
  Q --> W[Worker]
  W --> S3
  W --> DDB
  W --> AI[AI pipeline<br/>speech, vision, agents]
```

1. **Upload:** the browser uploads the clip straight to S3 through a short-lived presigned URL, then starts a job.
2. **Queue:** the API checks the media with ffprobe and puts exactly one message on SQS.
3. **Process:** a worker takes the job with a DynamoDB lease and heartbeat. It runs the stages: extract audio and frames, transcribe, align, look at frames, write the recipe, verify it. It saves a checkpoint after every stage, so a retry never repeats finished work. Failed messages go to a dead-letter queue after 3 tries.
4. **Review:** the user sees the recipe with evidence, answers open questions, and edits it. Every edit is a new version. The recipe exports to Markdown or JSON. **Delete** removes the video, every derived file and every record.

## Where AWS is used

![AWS architecture of ANDAAZ SE](docs/submission/AWS_ARCHITECTURE.svg)

| Part | AWS | In this repo |
|---|---|---|
| Video and artifact storage | **Amazon S3** (private bucket, presigned URLs) | `backend/app/adapters/aws/s3.py`, `infra/terraform/s3.tf` |
| Job queue with retries | **Amazon SQS** + dead-letter queue | `backend/app/adapters/aws/sqs.py`, `infra/terraform/sqs.tf` |
| Jobs, recipes, versions | **Amazon DynamoDB** (single table, GSI, TTL, PITR) | `backend/app/repositories/`, `infra/terraform/dynamodb.tf` |
| Speech, vision, recipe agents | **Amazon Bedrock** (Converse API), **Amazon Transcribe**, **Strands Agents** | `backend/app/pipeline/` |
| Least-privilege access, cost guard | **IAM** roles per service, **AWS Budgets** | `infra/terraform/iam.tf`, `budgets.tf` |
| Local AWS for development and the demo | **LocalStack** (S3, SQS, DynamoDB, STS) | `docker-compose.localstack.yml`, CI `localstack` job |

All infrastructure is defined in Terraform (`infra/terraform/`). The same code runs against real AWS or against LocalStack; only the endpoint changes.

## Run it locally

Needs Docker Desktop and Node 20+. It costs nothing and needs no AWS account.

```bash
git clone https://github.com/Swizknife/Winter-hack.git && cd Winter-hack
cd frontend && npm ci && VITE_USE_MOCKS=false npm run build && cd ..
docker compose -f docker-compose.yml -f docker-compose.localstack.yml up -d --build
```

Open <http://localhost:8080>. `VITE_USE_MOCKS=false` makes the web app talk to the real API (without it, it shows built-in demo data). This starts LocalStack and creates the bucket, queues and table. It also starts the API, the worker and the web app. The AI stages replay a recorded sample run (`PIPELINE_MODE=fixture`), so a job finishes in seconds. Upload a gajar ka halwa clip of 2 min 17 s to 5 min: the sample run is timed to a 136 s video.

| Mode | How to run it | AI |
|---|---|---|
| Sample AI (default) | the command above | recorded answers from `contracts/fixtures/` |
| Local AI | also add `-f docker-compose.localai.yml`, after `ollama pull qwen2.5vl:3b` and `ollama pull nomic-embed-text` | Strands Agents + Ollama, Whisper; slow on a laptop without a GPU |
| Real AWS | `terraform apply` in `infra/terraform/`, then `PIPELINE_MODE=aws`, `MODEL_CLIENT=converse` | Bedrock + Transcribe |

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

## Quality checks

Every pull request runs lint, strict type checks and about 1,500 tests. It also runs a secrets scan, dependency audits, a Terraform check, an API-schema drift check and a full LocalStack smoke test against S3, SQS and DynamoDB. Security rules are listed in [docs/SECURITY.md](docs/SECURITY.md).

```bash
uv sync --group dev && uv run pytest -q
```

## Repository map

| Path | What |
|---|---|
| `frontend/` | React + Vite web app |
| `backend/app/api`, `services`, `repositories` | FastAPI API, business rules, DynamoDB access |
| `backend/app/pipeline/` | AI pipeline: speech, vision, agents, verification |
| `backend/app/workers/` | Queue worker: lease, heartbeat, retries, checkpoints |
| `backend/app/contracts/` | Shared Pydantic models; `contracts/openapi.json` is generated from them |
| `infra/terraform/` | AWS infrastructure |
| `docs/` | Architecture, API, data model, AI pipeline, security, deployment |

## Team

Built for WeMakeDevs × AWS Winter Hacks 2026 by a team of four: frontend (M1), backend (M2), AI pipeline (M3), infrastructure and integration (M4).
