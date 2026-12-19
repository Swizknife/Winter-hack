"""The ``Embedder`` port (contracts/ports.py). ``image_keys`` are S3 keys, never URLs.

The adapter for Amazon Nova Multimodal Embeddings (embeddings/nova.py) puts text and images into one
vector space, so a sentence and a frame can be compared. ``fakes/embedder.py`` stands in until then.
"""

from backend.app.contracts.ports import Embedder

__all__ = ["Embedder"]
