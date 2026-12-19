#!/usr/bin/env bash
# Fail if the built frontend bundle contains anything that looks like a secret (SECURITY.md #1).
# Usage: bash scripts/check_bundle_secrets.sh frontend/dist
set -euo pipefail
dir="${1:-frontend/dist}"
[ -d "$dir" ] || { echo "no bundle at $dir"; exit 1; }
pattern='AKIA[0-9A-Z]{16}|aws_secret|AWS_SECRET|sk-[A-Za-z0-9_-]{20,}|Bearer [A-Za-z0-9._-]{20,}|X-Amz-Signature='
if grep -rEIl "$pattern" "$dir"; then
  echo "FAIL: possible secret in the frontend bundle (files above)"
  exit 1
fi
echo "OK: no secrets found in $dir"
