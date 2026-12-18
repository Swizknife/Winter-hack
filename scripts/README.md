# scripts/ (owner: M4, except `build_vocabulary.py` which is M3's)

| Script | What it does | Status |
|---|---|---|
| `check_ownership.py` | Fails a PR that changes files outside its branch owner's paths (AGENTS.md §2). `python scripts/check_ownership.py --base origin/develop --branch <branch>` prints `OK` | ✅ M4.1 |
| `aws_smoke.py` | STS, S3, DynamoDB, SQS, one Bedrock vision call, optional Transcribe (`--clip`). PASS/FAIL/SKIP per line, no URLs or secrets | ✅ M4.3 |
| `fixture_bootstrap.py` | Creates bucket, table and queues in moto-server for fixture mode (run by Compose) | ✅ M4.5 |
| `dlq_inspect.py` | Show / redrive dead-letter messages | M4.8 |
| `purge_expired.py` | Delete jobs past `RETENTION_DAYS` (`--dry-run`) | M4.8 |
| `empty_bucket.py` | Empty the dev bucket before `terraform destroy` | M4.8 |
| `check_bundle_secrets.sh` | Fails if the frontend build contains anything that looks like a key, token or signed URL. `bash scripts/check_bundle_secrets.sh frontend/dist` | ✅ M4.6 |
