"""S3 implementation of the ObjectStore port (INTEGRATION_CONTRACT §8.1). Owner: M4."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError
from pydantic import BaseModel

from backend.app.adapters.aws.clients import client
from backend.app.core.settings import Settings


class S3ObjectStore:
    def __init__(self, settings: Settings, s3: Any | None = None) -> None:
        self._bucket = settings.recipe_bucket
        self._s3 = s3 or client("s3", settings)

    def put_json(self, key: str, obj: BaseModel | dict[str, Any]) -> None:
        if isinstance(obj, BaseModel):
            body = obj.model_dump_json(by_alias=True).encode()
        else:
            body = json.dumps(obj, ensure_ascii=False).encode()
        self._s3.put_object(
            Bucket=self._bucket, Key=key, Body=body, ContentType="application/json"
        )

    def get_json(self, key: str) -> dict[str, Any]:
        resp = self._s3.get_object(Bucket=self._bucket, Key=key)
        data: dict[str, Any] = json.loads(resp["Body"].read())
        return data

    def put_file(self, key: str, path: Path, content_type: str) -> None:
        self._s3.upload_file(
            str(path), self._bucket, key, ExtraArgs={"ContentType": content_type}
        )

    def download(self, key: str, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._s3.download_file(self._bucket, key, str(path))

    def head(self, key: str) -> dict[str, Any] | None:
        try:
            resp: dict[str, Any] = self._s3.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        return resp

    def exists(self, key: str) -> bool:
        return self.head(key) is not None

    def presign_put(self, key: str, content_type: str, ttl_s: int) -> str:
        url: str = self._s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": self._bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=ttl_s,
        )
        return url

    def presign_get(self, key: str, ttl_s: int) -> str:
        url: str = self._s3.generate_presigned_url(
            "get_object", Params={"Bucket": self._bucket, "Key": key}, ExpiresIn=ttl_s
        )
        return url

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object under prefix (must end with '/'). Returns the count deleted."""
        if not prefix or not prefix.endswith("/"):
            raise ValueError("prefix must be non-empty and end with '/'")
        deleted = 0
        paginator = self._s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            for i in range(0, len(keys), 1000):
                batch = keys[i : i + 1000]
                self._s3.delete_objects(
                    Bucket=self._bucket, Delete={"Objects": batch, "Quiet": True}
                )
                deleted += len(batch)
        return deleted
