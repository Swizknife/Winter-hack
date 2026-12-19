"""The per-job embedding cache, ``artifacts/embeddings.npz`` (docs/AI_PIPELINE.md §2.7).

Entries are keyed by a content hash: ``sha256(model id, kind, content)`` for the text itself, and
for an image the key of its JPEG (frames are written once per job, and a frame's key holds its
decoded time, so the key names the content). The file holds two arrays, ``keys`` and ``vectors``,
and is read without pickles. A file that cannot be read, or whose shapes disagree, is treated as
empty: a cache may be slow to rebuild but is never a reason to fail the job.
"""

from __future__ import annotations

import hashlib
import zipfile
import zlib
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

Vector = NDArray[np.float64]


class CacheStore(Protocol):
    def exists(self, key: str) -> bool: ...
    def put_file(self, key: str, path: Path, content_type: str) -> None: ...
    def download(self, key: str, path: Path) -> None: ...


def entry_key(model_id: str, kind: str, content: str) -> str:
    return hashlib.sha256(f"{model_id}\x00{kind}\x00{content}".encode()).hexdigest()


class EmbeddingCache:
    def __init__(self, vectors: dict[str, Vector] | None = None) -> None:
        self._vectors: dict[str, Vector] = dict(vectors or {})
        self.dirty = False

    def __len__(self) -> int:
        return len(self._vectors)

    def get(self, key: str) -> Vector | None:
        return self._vectors.get(key)

    def put(self, key: str, vector: Vector) -> None:
        self._vectors[key] = vector
        self.dirty = True

    @classmethod
    def load(cls, store: CacheStore, key: str, workdir: Path) -> EmbeddingCache:
        if not store.exists(key):
            return cls()
        path = workdir / "embeddings.npz"
        try:
            workdir.mkdir(parents=True, exist_ok=True)
            store.download(key, path)
            with np.load(path, allow_pickle=False) as data:
                keys, vectors = data["keys"], np.asarray(data["vectors"], dtype=np.float64)
            if (
                keys.ndim != 1
                or vectors.ndim != 2
                or len(keys) != len(vectors)
                or not np.isfinite(vectors).all()
            ):
                return cls()
            return cls({str(k): v for k, v in zip(keys.tolist(), vectors, strict=True)})
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error):
            return cls()

    def save(self, store: CacheStore, key: str, workdir: Path) -> None:
        """Write the cache when something was added. Entries of another dimension than the first are
        not stored."""
        if not self.dirty or not self._vectors:
            return
        workdir.mkdir(parents=True, exist_ok=True)
        path = workdir / "embeddings.npz"
        keys = sorted(self._vectors)
        dim = len(self._vectors[keys[0]])
        keys = [k for k in keys if len(self._vectors[k]) == dim]
        np.savez_compressed(
            path, keys=np.array(keys), vectors=np.stack([self._vectors[k] for k in keys])
        )
        store.put_file(key, path, "application/octet-stream")
        self.dirty = False
