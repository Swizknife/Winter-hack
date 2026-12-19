# infra/terraform (owner: M4)

Creates every AWS resource ANDAAZ SE needs for the local Compose demo (DEPLOYMENT.md §2).

| File | Creates |
|---|---|
| `s3.tf` | Private bucket `andaaz-<env>-<account>`: Block Public Access, SSE-S3, TLS-only policy, CORS for `app_origin` only, lifecycle (abort uploads after 1 day, expire `jobs/` after `retention_days`) |
| `sqs.tf` | `andaaz-<env>-jobs` (visibility 900 s, long-poll 20 s) + DLQ (maxReceive 3, 14-day retention) |
| `dynamodb.tf` | Table `andaaz-<env>`: PK/SK, GSI1, TTL `ttl`, PITR, on-demand |
| `iam.tf` | Roles `andaaz-<env>-api`, `-worker`, `-eval` (SECURITY.md §3), assumable by the team's SSO roles |
| `budgets.tf` | Monthly budget with 50/80/100 % email alerts (tag `Project=andaaz-se`) |

## Use

```bash
aws configure sso --profile andaaz-dev          # once
aws sts get-caller-identity --profile andaaz-dev
cp dev.tfvars.example dev.tfvars                # fill in; dev.tfvars is git-ignored
terraform init
terraform fmt -check && terraform validate
terraform plan  -var-file=dev.tfvars            # paste the summary (no ARNs/secrets) in the PR
terraform apply -var-file=dev.tfvars
terraform output                                # copy RECIPE_BUCKET, JOBS_TABLE, JOBS_QUEUE_URL, JOBS_DLQ_URL into .env
```

Tear down: `uv run python scripts/empty_bucket.py` first, then `terraform destroy -var-file=dev.tfvars`.

## Notes

- **Bedrock ARNs:** `bedrock_model_arns` must list every model M3 calls. For a cross-region
  inference profile, list the profile ARN **and** the foundation-model ARN in each region it routes to.
  Converse/ConverseStream are authorized by `bedrock:InvokeModel*`.
- **Budget tag filter:** activate the `Project` cost-allocation tag in Billing, or the budget sees $0.
  The tag can take up to 24 h to appear.
- **Transcribe vocabulary** `andaaz-cooking-hi` is created by M3's `scripts/build_vocabulary.py`, not here.
- **State** is local (one operator). Never commit `*.tfstate`.
- **IAM negative test (G1):** with the api role, a Bedrock call must fail with AccessDenied; with the
  worker role, `s3 cp` to a key outside `jobs/` must fail.
