"""The ``Embedder`` port on Amazon Nova Multimodal Embeddings (docs/AI_PIPELINE.md §2.7): text and
pictures as vectors of one space, so a sentence can be compared with a frame.

The model takes one item per request. Both sides of every comparison are embedded for the same
purpose (``GENERIC_INDEX``): this is a comparison of equals, not a search with a query. The md files
name neither purpose nor dimension, so both are constants in config.py, for an A/B run to change.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from backend.app.pipeline.config import EMBED_CONCURRENCY, EMBED_DIMENSION, EMBED_PURPOSE

SCHEMA_VERSION = "nova-multimodal-embed-v1"
MAX_CHARS = 8192


def space(model_id: str) -> str:
    """What makes two vectors comparable: part of every key of the job's embedding cache."""
    return f"{model_id}/{EMBED_DIMENSION}/{EMBED_PURPOSE}"


class NovaEmbedder:
    def __init__(
        self,
        bedrock_runtime: Any,
        model_id: str,
        images: Callable[[str], bytes],
        *,
        concurrency: int = EMBED_CONCURRENCY,
    ) -> None:
        self._client, self._model_id, self._images = bedrock_runtime, model_id, images
        self._concurrency = concurrency

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return self._all(self._text, texts)

    def embed_images(self, image_keys: list[str]) -> list[list[float]]:
        return self._all(self._image, image_keys)

    def _all(self, one: Callable[[str], list[float]], items: Sequence[str]) -> list[list[float]]:
        if len(items) <= 1 or self._concurrency <= 1:
            return [one(item) for item in items]
        with ThreadPoolExecutor(max_workers=min(self._concurrency, len(items))) as pool:
            return list(pool.map(one, items))

    def _text(self, text: str) -> list[float]:
        return self._embed({"text": {"truncationMode": "END", "value": text[:MAX_CHARS]}})

    def _image(self, key: str) -> list[float]:
        data = base64.b64encode(self._images(key)).decode()
        return self._embed(
            {
                "image": {
                    "detailLevel": "STANDARD_IMAGE",
                    "format": "jpeg",
                    "source": {"bytes": data},
                }
            }
        )

    def _embed(self, content: dict[str, Any]) -> list[float]:
        body = {
            "schemaVersion": SCHEMA_VERSION,
            "taskType": "SINGLE_EMBEDDING",
            "singleEmbeddingParams": {
                "embeddingPurpose": EMBED_PURPOSE,
                "embeddingDimension": EMBED_DIMENSION,
                **content,
            },
        }
        response = self._client.invoke_model(
            modelId=self._model_id,
            body=json.dumps(body, ensure_ascii=False).encode(),
            contentType="application/json",
            accept="application/json",
        )
        [answer] = json.loads(response["body"].read())["embeddings"]
        return [float(x) for x in answer["embedding"]]
