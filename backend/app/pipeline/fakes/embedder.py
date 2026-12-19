"""FakeEmbedder: deterministic stand-in vectors for the ``Embedder`` port. No model, no network.

Text becomes a hashed bag of words (so two sentences that share words are close, which is all the
alignment tests need). An image becomes the bag of words of its caption when one is given for its
key, otherwise a zero vector, which is
similar to nothing.
``text_vectors`` and ``image_vectors`` set exact vectors for chosen inputs. ``text_calls`` and
``image_calls`` record
every request, for tests.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping, Sequence

DIM = 256
_WORD = re.compile(r"\w+")


def bag_of_words(text: str, dim: int = DIM) -> list[float]:
    vector = [0.0] * dim
    for word in _WORD.findall(text.casefold()):
        digest = hashlib.sha1(word.encode(), usedforsecurity=False).digest()
        vector[int.from_bytes(digest[:4], "big") % dim] += 1.0 if digest[4] % 2 else -1.0
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector] if norm else vector


class FakeEmbedder:
    def __init__(
        self,
        *,
        text_vectors: Mapping[str, Sequence[float]] | None = None,
        image_vectors: Mapping[str, Sequence[float]] | None = None,
        captions: Mapping[str, str] | None = None,
        dim: int = DIM,
    ) -> None:
        self._text = {k: list(v) for k, v in (text_vectors or {}).items()}
        self._image = {k: list(v) for k, v in (image_vectors or {}).items()}
        self._captions = dict(captions or {})
        self._dim = dim
        self.text_calls: list[list[str]] = []
        self.image_calls: list[list[str]] = []

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.text_calls.append(list(texts))
        return [self._text.get(t) or bag_of_words(t, self._dim) for t in texts]

    def embed_images(self, image_keys: list[str]) -> list[list[float]]:
        self.image_calls.append(list(image_keys))
        return [
            self._image.get(k) or bag_of_words(self._captions.get(k, ""), self._dim)
            for k in image_keys
        ]
