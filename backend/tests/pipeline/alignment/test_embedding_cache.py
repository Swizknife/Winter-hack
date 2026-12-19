"""embeddings/cache.py and fakes/embedder.py (docs/AI_PIPELINE.md §2.7: "keyed by a content
hash")."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from backend.app.pipeline.embeddings.cache import EmbeddingCache, entry_key
from backend.app.pipeline.fakes import FakeEmbedder, MemoryStore

KEY = "jobs/j/artifacts/embeddings.npz"


def saved(tmp_path: Path) -> MemoryStore:
    store, cache = MemoryStore(), EmbeddingCache()
    cache.put("b", np.array([1.0, 2.0]))
    cache.put("a", np.array([3.0, 4.0]))
    cache.save(store, KEY, tmp_path / "w")
    return store


def test_the_cache_round_trips_exactly(tmp_path: Path) -> None:
    loaded = EmbeddingCache.load(saved(tmp_path), KEY, tmp_path / "other")
    a, b = loaded.get("a"), loaded.get("b")
    assert len(loaded) == 2 and a is not None and b is not None
    assert a.tolist() == [3.0, 4.0] and b.tolist() == [1.0, 2.0] and loaded.get("c") is None


def test_keys_separate_model_kind_and_content_and_do_not_hold_the_text() -> None:
    keys = {
        entry_key("m1", "text", "घी"),
        entry_key("m2", "text", "घी"),
        entry_key("m1", "image", "घी"),
        entry_key("m1", "text", "तेल"),
    }
    assert len(keys) == 4 and all(len(k) == 64 and "घी" not in k for k in keys)


def test_nothing_new_writes_nothing(tmp_path: Path) -> None:
    store = saved(tmp_path)
    EmbeddingCache.load(store, KEY, tmp_path / "w").save(store, KEY, tmp_path / "w")
    EmbeddingCache().save(store, "jobs/j/empty.npz", tmp_path / "w")
    assert store.writes == [KEY]


@pytest.mark.parametrize(
    "damage", ["empty", "text", "truncated", "zip_magic", "flipped", "other_arrays", "nan"]
)
def test_a_damaged_cache_is_treated_as_empty(tmp_path: Path, damage: str) -> None:
    store = saved(tmp_path)
    good = store.objects[KEY]
    if damage in ("other_arrays", "nan"):
        path = tmp_path / "bad.npz"
        if damage == "nan":
            np.savez(path, keys=np.array(["a"]), vectors=np.array([[np.nan, 1.0]]))
        else:
            np.savez(path, something=np.array([1.0]))
        store.objects[KEY] = path.read_bytes()
    else:
        middle = len(good) // 4
        store.objects[KEY] = {
            "empty": b"",
            "text": b"hello",
            "truncated": good[: len(good) // 2],
            "zip_magic": b"PK\x03\x04junk",
            "flipped": good[:middle]
            + bytes(255 - x for x in good[middle : middle + 40])
            + good[middle + 40 :],
        }[damage]
    assert len(EmbeddingCache.load(store, KEY, tmp_path / "w")) == 0


def test_a_missing_cache_is_empty(tmp_path: Path) -> None:
    assert len(EmbeddingCache.load(MemoryStore(), KEY, tmp_path)) == 0


def test_fake_embedder_is_deterministic_and_similar_text_is_closer() -> None:
    fake = FakeEmbedder(captions={"k": "ghee in the pan"})
    a, b, c = (
        np.array(v)
        for v in fake.embed_texts(["ghee in the pan", "add ghee to the pan", "milk boils"])
    )
    assert np.allclose(a, fake.embed_texts(["ghee in the pan"])[0]) and a @ b > a @ c
    image, unknown = fake.embed_images(["k", "other"])
    assert np.allclose(image, a) and not any(unknown)
    assert fake.text_calls[0][0] == "ghee in the pan" and fake.image_calls == [["k", "other"]]
