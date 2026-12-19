#!/usr/bin/env python3
"""Delete every object in the configured RECIPE_BUCKET before `terraform destroy`. Owner: M4.

    uv run python scripts/empty_bucket.py            # dry run: counts only
    uv run python scripts/empty_bucket.py --yes      # really delete

Refuses any bucket whose name does not start with "andaaz-".
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.adapters.aws.clients import client  # noqa: E402
from backend.app.core.settings import PipelineMode, QueueMode, Settings  # noqa: E402


def empty(s3: Any, bucket: str, *, really: bool) -> int:
    if not bucket.startswith("andaaz-"):
        raise SystemExit(f"refusing: bucket '{bucket}' is not an andaaz- bucket")
    count = 0
    paginator = s3.get_paginator("list_object_versions")
    for page in paginator.paginate(Bucket=bucket):
        items = [
            {"Key": v["Key"], "VersionId": v["VersionId"]}
            for v in page.get("Versions", []) + page.get("DeleteMarkers", [])
        ]
        for i in range(0, len(items), 1000):
            batch = items[i : i + 1000]
            if really:
                s3.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
            count += len(batch)
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="actually delete (default: dry run)")
    args = parser.parse_args(argv)
    s = Settings(pipeline_mode=PipelineMode.FIXTURE, queue_mode=QueueMode.LOCAL)
    n = empty(client("s3", s), s.recipe_bucket, really=args.yes)
    print(f"{'deleted' if args.yes else 'would delete'} {n} objects from {s.recipe_bucket}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
