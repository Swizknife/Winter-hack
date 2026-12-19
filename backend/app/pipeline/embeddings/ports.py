"""The ``Embedder`` port (INTEGRATION_CONTRACT §8.1). Replaced by the Protocol in M2's contracts/ports.py when it
exists. The adapter for Amazon Nova Multimodal Embeddings (embeddings/nova.py) puts text and images into one vector
space, so a sentence and a frame can be compared. ``fakes/embedder.py`` stands in until then."""

from __future__ import annotations

from typing import Protocol


class Embedder(Protocol):
    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    def embed_images(self, image_keys: list[str]) -> list[list[float]]:
        """``image_keys`` are S3 keys of frame JPEGs (never URLs); the adapter reads the images from the store."""
        ...
