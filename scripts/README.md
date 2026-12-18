# scripts/ (owner: M4, except `build_vocabulary.py` which is M3's)

| Script | What it does | Status |
|---|---|---|
| `check_ownership.py` | Fails a PR that changes files outside its branch owner's paths (AGENTS.md §2). `python scripts/check_ownership.py --base origin/develop --branch <branch>` prints `OK` | ✅ M4.1 |
| `aws_smoke.py` | STS, S3, DynamoDB, SQS, one Bedrock vision call, optional Transcribe (`--clip`). PASS/FAIL/SKIP per line, no URLs or secrets | ✅ M4.3 |
| `fixture_bootstrap.py` | Creates bucket, table and queues in moto-server for fixture mode (run by Compose) | ✅ M4.5 |
| `dlq_inspect.py` | Queue and DLQ counts + dead-lettered job IDs (exit 1 if the DLQ is not empty). `--redrive job_…` moves one job back | ✅ M4.8 |
| `purge_expired.py` | Delete jobs past `RETENTION_DAYS` (`--dry-run`). Waits for M2's `JobRepository.delete_job` (only M2 writes DynamoDB code) | ⏳ after G2 |
| `empty_bucket.py` | Empty the bucket before `terraform destroy`. Dry run by default, `--yes` deletes, refuses non-`andaaz-` buckets | ✅ M4.8 |
| `check_bundle_secrets.sh` | Fails if the frontend build contains anything that looks like a key, token or signed URL. `bash scripts/check_bundle_secrets.sh frontend/dist` | ✅ M4.6 |
