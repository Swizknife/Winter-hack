# DEPLOYMENT.md — Local Demo Deployment and Operations

| Field | Value |
|---|---|
| Owner | Member 4 |
| Decided target | **Local Docker Compose demo** that calls **real AWS** (S3, Transcribe, Bedrock, SQS, DynamoDB) |
| Cloud hosting | Documented as future work (§7). Not implemented in the MVP |

---

## 1. Topology

```
localhost:8080 ── caddy ──┬── /            → frontend/dist (static)
                          └── /api, /healthz, /readyz → api:8000 (uvicorn)
worker (×N replicas) ── SQS long-poll ── pipeline stages ── AWS
```

## 2. One-time AWS setup (M4)

1. Pick the region (`us-east-1` provisional), enable Bedrock model access (Claude Opus 5.5, Nova Multimodal Embeddings, Cohere Embed v4, optionally Fable 5.2, and the secondary judge model), and confirm with the commands in [ENVIRONMENT.md §5](ENVIRONMENT.md#5-model-access-verification-m4-g1).
2. `cd infra/terraform && terraform init && terraform apply -var env=demo -var app_origin=http://localhost:8080`. This creates:
   - the private bucket (BPA, SSE, CORS, lifecycle) and TLS-only bucket policy,
   - the SQS queue and DLQ with redrive,
   - the DynamoDB table with GSI1, TTL and PITR,
   - the IAM roles and policies `andaaz-api`, `andaaz-worker` and `andaaz-eval`, assumable by team SSO users,
   - an AWS Budgets monthly budget with alerts at 50, 80 and 100 % to the team email list (variable),
   - the Transcribe custom vocabulary `andaaz-cooking-hi` (from `scripts/build_vocabulary.py` output; or created by the script, see M3).
3. Copy the Terraform outputs into `.env` (`RECIPE_BUCKET`, `JOBS_QUEUE_URL`, `JOBS_DLQ_URL`, `JOBS_TABLE`).
4. Run the smoke test: `uv run python scripts/aws_smoke.py`. It runs sts identity, a bucket put/get/delete under `jobs/smoke/`, one Transcribe job on a 5 s hi-IN clip, one Bedrock vision call with one image, one Nova embedding, and SQS send/receive. It prints PASS/FAIL per check (it never prints credentials or URLs).

## 3. Running the demo

```bash
cp .env.example .env          # fill names from Terraform outputs; AWS_PROFILE=andaaz-dev
cd frontend && npm ci && npm run build && cd ..
docker compose up -d --build --scale worker=2
curl -fsS localhost:8080/healthz && curl -fsS localhost:8080/readyz
open http://localhost:8080    # (Windows: start http://localhost:8080)
```

**Fixture mode** (no AWS, for M1 and CI): `docker compose -f docker-compose.yml -f docker-compose.fixture.yml up` sets `PIPELINE_MODE=fixture` and `QUEUE_MODE=local`, and uses moto-server for S3, DynamoDB and SQS in a sidecar container (no real AWS calls).

**LocalStack mode** (the demo setup: $0, no AWS account or card). LocalStack, an AWS open-source emulator allowed by the Winter Hacks rules, runs S3, SQS and DynamoDB on the laptop:

```bash
cd frontend && npm ci && VITE_USE_MOCKS=false npm run build && cd ..
docker compose -f docker-compose.yml -f docker-compose.localstack.yml up -d --build
open http://localhost:8080
```

- Option C (sample AI answers): the default, `PIPELINE_MODE=fixture`.
  - **Demo video:** the recipe is always the recorded gajar ka halwa run, timed to a 136.4 s video, while the uploaded clip is still converted by ffmpeg and played back. Upload a **gajar ka halwa clip between 2 min 17 s and 5 min**, so the evidence timestamps fall inside it. A shorter clip still finishes, but saving answers or edits fails with `timestamp … is outside the video`. The API accepts 30 s to 5 min (`MIN_DURATION_S`, `MAX_DURATION_S`).
- Option B (local AI): install Ollama on the laptop, run `ollama pull qwen2.5vl:3b` and `ollama pull nomic-embed-text`, then add the local-AI file: `docker compose -f docker-compose.yml -f docker-compose.localstack.yml -f docker-compose.localai.yml up -d --build`. It sets `MODEL_CLIENT=ollama` (Strands + Ollama, Whisper; no AWS calls) and keeps the Whisper model in the `whisper-cache` volume. Expect about 20 minutes per minute of video on a 16 GB laptop without a GPU.
- LocalStack is pinned to `4.12.0`, the last Community image that starts without a LocalStack auth token. The CI `localstack` job runs `fixture_bootstrap.py` and `aws_smoke.py` against it.

## 4. Containers

| Service | Image | Notes |
|---|---|---|
| `api` | `backend/Dockerfile` target `api` (python:3.12-slim + ffmpeg/ffprobe) | Non-root user, read-only root FS, `~/.aws` mounted read-only, healthcheck `/healthz` |
| `worker` | same Dockerfile, target `worker` | CPU limit 2, memory limit 3 GB, tmpfs `/work` (per-job workdir), graceful stop 60 s (finishes the current stage boundary) |
| `caddy` | `caddy:2` | Serves `frontend/dist`, reverse proxy, security headers ([SECURITY.md §5](SECURITY.md#5-secure-development-rules-enforced-via-agentsmd-and-ci)) |
| `moto` (fixture override only) | `motoserver/moto` | Local S3, DynamoDB and SQS |

## 5. Operations runbook

| Task | Command |
|---|---|
| Logs | `docker compose logs -f api worker` (JSON; no content) |
| Queue depth / DLQ | `uv run python scripts/dlq_inspect.py` (counts + job IDs) |
| Redrive DLQ | `uv run python scripts/dlq_inspect.py --redrive <jobId>` (after a fix) |
| Purge expired | `uv run python scripts/purge_expired.py --dry-run` then without `--dry-run` |
| Stop spend | `docker compose stop worker` |
| Tear down AWS | `terraform destroy -var env=demo` (empties the bucket first via `scripts/empty_bucket.py`) |

## 6. Monitoring (MVP level)

- **Health:** `/healthz` (liveness) and `/readyz` (DynamoDB, S3, SQS reachability).
- **Logs:** structured JSON with `requestId`/`jobId`, stage latency, model calls and tokens.
- **Alerts:** AWS Budgets thresholds. DLQ depth is checked by `dlq_inspect.py` before each demo and in the release checklist.
- **Metrics:** per-job `metrics.json`. The eval harness aggregates latency and cost.
- **Deferred (hardening/future):** CloudWatch dashboards and alarms (DLQ > 0, Bedrock throttles), OpenTelemetry tracing.

## 7. Future cloud deployment (not in MVP)

| Option | When | Notes |
|---|---|---|
| Single EC2 + the same Compose + Caddy auto-TLS | First public demo | Instance role replaces SSO profiles. Same images |
| ECS Fargate (api + worker services) + ALB + S3/CloudFront for the frontend | Multi-user production | Worker autoscaling on SQS depth. Secrets in SSM Parameter Store |
| Cognito | P2 accounts | Replaces the anonymous owner token. Migrate the owner hash to a user ID |

The application needs no code changes for these options beyond configuration (credentials from the instance or task role, `COOKIE_SECURE=true`, `APP_ORIGIN`).

## 8. Release checklist (G6)

- [ ] `terraform plan` shows no drift.
- [ ] Smoke test PASS.
- [ ] CI green on `main`.
- [ ] E2E fixture green; real-AWS gajar ka halwa run recorded.
- [ ] DLQ empty; budget alarms configured.
- [ ] Final eval report attached; guardrails met.
- [ ] Demo recording saved (not in git if it shows people without consent for publication).
