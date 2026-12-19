"""The ``Embedder`` port on a text model of Ollama. Such a model knows no pictures, so the align
stage compares speech only with the descriptions of what was seen."""

from __future__ import annotations

from typing import Any


def task_prefix(model_id: str) -> str:
    """nomic-embed-text was trained with the task in front of each text."""
    return "clustering: " if model_id.startswith("nomic-embed-text") else ""


class OllamaEmbedder:
    def __init__(self, client: Any, model_id: str) -> None:
        """``client`` is an ``ollama.Client``."""
        self._client, self._model_id = client, model_id

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        prefix = task_prefix(self._model_id)
        try:
            answer = self._client.embed(model=self._model_id, input=[prefix + t for t in texts])
        except ConnectionError as exc:
            raise TimeoutError("Ollama did not answer") from exc
        return [[float(x) for x in vector] for vector in answer.embeddings]

    def embed_images(self, image_keys: list[str]) -> list[list[float]]:
        raise NotImplementedError("a text embedding model cannot read pictures")
