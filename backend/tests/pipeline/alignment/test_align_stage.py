"""alignment/stage.py (docs/AI_PIPELINE.md §2.7): the whole ``align`` stage, with FakeEmbedder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from alignkit import JOB, fid, make_store, obs, utt

from backend.app.pipeline.alignment.stage import align_job_evidence
from backend.app.pipeline.context import CallBudget, StageCancelled, StageError
from backend.app.pipeline.fakes import FakeEmbedder, FakeTextModel, FakeVision, MemoryStore
from backend.app.pipeline.keys import (
    alignment_key,
    embeddings_key,
    evidence_bundle_key,
    frames_key,
    observations_key,
    transcript_key,
)
from backend.app.pipeline.speech.normalize_llm import normalize_job_speech, speech_normalized_key
from backend.app.pipeline.vision.analyze import analyze_job_vision

FIXTURES = Path(__file__).resolve().parents[4] / "contracts" / "fixtures" / "gajar_ka_halwa"
BUNDLE, DETAIL, CACHE = evidence_bundle_key(JOB), alignment_key(JOB), embeddings_key(JOB)
GHEE = {"u-0001": [("ingredient", "ghee")]}


def run(
    store: MemoryStore, tmp_path: Path, embedder: FakeEmbedder | None = None, **kwargs: Any
) -> Any:
    kwargs.setdefault("embedding_model_id", "fake")
    return align_job_evidence(
        JOB, store=store, embedder=embedder or FakeEmbedder(), workdir=tmp_path / "w", **kwargs
    )


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fixture_store(*, golden_observations: bool = True) -> MemoryStore:
    store = MemoryStore()
    store.put_json(transcript_key(JOB), fixture("transcript.json"))
    store.put_json(frames_key(JOB), fixture("frames.json"))
    normalize_job_speech(JOB, store=store, text_model=FakeTextModel(), budget=CallBudget())
    if golden_observations:
        store.put_json(observations_key(JOB), fixture("observations.json"))
    else:
        analyze_job_vision(JOB, store=store, vision=FakeVision(), budget=CallBudget())
    return store


def one(store: MemoryStore) -> dict[str, Any]:
    [pair] = store.get_json(DETAIL)["pairs"]
    return dict(pair)


def simple(**kwargs: Any) -> MemoryStore:
    return make_store(
        [utt("u-0001", 10.0, 12.0)],
        [obs("v-0001", 10.5, 11.0, "ingredient", "ghee", "ghee")],
        GHEE,
        **kwargs,
    )


# --- the golden fixture
# ----------------------------------------------------------------------------


def test_the_golden_fixture_gives_all_golden_events_the_three_second_rule_can_make(
    tmp_path: Path,
) -> None:
    store = fixture_store()
    run(store, tmp_path)
    ours, golden = store.get_json(BUNDLE), fixture("evidence_bundle.json")
    fields = ("id", "startS", "endS", "utteranceIds", "observationIds", "provenance")
    got = {e["id"]: {f: e[f] for f in fields} for e in ours["alignment"]}
    want = {e["id"]: {f: e[f] for f in fields} for e in golden["alignment"]}
    # The fixture links "thick mixture" (92.0 s) to "cook until it dries", which ended 9.5 s
    # earlier. ALIGN_PAD_S is 3.
    assert want.pop("ev-0009")["observationIds"] == ["v-0008"]
    assert got.pop("ev-0009") == {
        "id": "ev-0009",
        "startS": 79.0,
        "endS": 82.5,
        "utteranceIds": ["u-0009"],
        "observationIds": [],
        "provenance": "spoken",
    }
    assert got == want
    assert {k: ours[k] for k in ("jobId", "transcript", "frames", "observations")} == {
        k: golden[k] for k in ("jobId", "transcript", "frames", "observations")
    }
    assert any(e["observationId"] == "v-0008" for e in ours["evidence"])  # still there to be cited


def test_the_silent_milk_pour_is_a_visual_event_and_the_ghee_is_both_said_and_shown(
    tmp_path: Path,
) -> None:
    store = fixture_store()
    run(store, tmp_path)
    by_observation = {
        o: e for e in store.get_json(BUNDLE)["alignment"] for o in e["observationIds"]
    }
    milk, ghee = by_observation["v-0007"], by_observation["v-0004"]
    assert (milk["provenance"], milk["utteranceIds"], milk["alignmentScore"]) == ("visual", [], 0.0)
    assert (ghee["provenance"], ghee["utteranceIds"]) == ("spoken_and_visual", ["u-0004"])


def test_every_reference_in_the_bundle_resolves(tmp_path: Path) -> None:
    for golden in (True, False):  # the hand-written observations, then the vision stage's own
        store = fixture_store(golden_observations=golden)
        run(store, tmp_path)
        bundle = store.get_json(BUNDLE)
        assert set(bundle) == {
            "jobId",
            "transcript",
            "frames",
            "observations",
            "evidence",
            "alignment",
        }
        ids = {
            "utteranceId": {u["id"]: u for u in bundle["transcript"]["utterances"]},
            "frameId": {f["id"]: f for f in bundle["frames"]},
            "observationId": {o["id"]: o for o in bundle["observations"]},
        }
        kinds = {"speech": "utteranceId", "frame": "frameId", "visual_observation": "observationId"}
        assert [e["id"] for e in bundle["evidence"]] == [
            f"e-{i + 1:04d}" for i in range(len(bundle["evidence"]))
        ]
        for e in bundle["evidence"]:
            assert [k for k in ids if e[k] is not None] == [kinds[e["kind"]]] and e["endS"] >= e[
                "startS"
            ]
            source = ids[kinds[e["kind"]]][e[kinds[e["kind"]]]]
            assert e["startS"] == source.get("startS", source.get("tS"))
            assert e["textOriginal"] == (source["textOriginal"] if e["kind"] == "speech" else None)
        known = {e["id"] for e in bundle["evidence"]}
        for n, event in enumerate(bundle["alignment"], start=1):
            assert (
                event["id"] == f"ev-{n:04d}"
                and event["evidenceIds"]
                and set(event["evidenceIds"]) <= known
            )
            assert 0.0 <= event["alignmentScore"] <= 1.0


# --- the score
# -------------------------------------------------------------------------------------


def test_the_score_uses_the_translation_the_description_and_the_sharpest_frame(
    tmp_path: Path,
) -> None:
    store = make_store(
        [utt("u-0001", 10.0, 12.0, text="घी डालो", translation="said")],
        [
            obs(
                "v-0001",
                13.0,
                14.0,
                "ingredient",
                "ghee",
                "ghee",
                description="seen",
                frames=[13.0, 14.0],
            )
        ],
        GHEE,
        sharpness={13.0: 10.0, 14.0: 90.0},
    )
    sharp = f"jobs/{JOB}/frames/{fid(14.0)}.jpg"
    embedder = FakeEmbedder(
        text_vectors={"said": [1.0, 0.0], "seen": [0.6, 0.8]}, image_vectors={sharp: [0.8, 0.6]}
    )
    run(store, tmp_path, embedder)
    pair = one(store)
    assert pair["components"] == {
        "temporal": 0.666667,
        "textText": 0.6,
        "crossModal": 0.8,
        "lexicon": 1.0,
    }
    assert (
        pair["score"] == pytest.approx(0.4 * 2 / 3 + 0.25 * 0.6 + 0.2 * 0.8 + 0.15, abs=1e-5)
        and pair["matched"]
    )
    assert embedder.text_calls == [["said", "seen"]] and embedder.image_calls == [[sharp]]


def test_without_a_translation_the_original_text_is_compared(tmp_path: Path) -> None:
    store = make_store(
        [utt("u-0001", 10.0, 12.0, text="घी डालो", translation=None)], [obs("v-0001", 10.5)]
    )
    embedder = FakeEmbedder()
    run(store, tmp_path, embedder)
    assert "घी डालो" in embedder.text_calls[0]


def test_temporal_mode_uses_time_alone_and_calls_no_model(tmp_path: Path) -> None:
    store, embedder = simple(), FakeEmbedder()
    run(store, tmp_path, embedder, mode="temporal")
    assert embedder.text_calls == [] and embedder.image_calls == [] and not store.exists(CACHE)
    assert one(store)["score"] == 1.0 and store.get_json(DETAIL)["mode"] == "temporal"


def test_a_pair_matched_on_time_alone_that_names_another_ingredient_is_marked(
    tmp_path: Path,
) -> None:
    store = make_store(
        [utt("u-0001", 10.0, 12.0, translation="now the sugar")],
        [obs("v-0001", 10.5, 11.0, "action", "pour milk", "milk", description="white liquid")],
        {"u-0001": [("ingredient", "sugar")]},
    )
    outcome = run(store, tmp_path)
    pair = one(store)
    assert pair["matched"] and pair["ingredientConflict"] and pair["components"]["lexicon"] == 0.0
    assert outcome.metrics["pairs_matched_ingredient_conflict"] == 1.0


# --- what is kept
# ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "status", "kept"),
    [
        ("नमस्ते दोस्तों", "ok", False),
        ("नमस्ते दोस्तों", "not_analyzed", True),
        ("नमस्ते दोस्तों", "text_mismatch", True),
        ("अब 500 gram डालो", "ok", True),
        ("दादी वाला गाजर का हलवा", "ok", True),
    ],
)
def test_speech_the_model_missed_is_kept_as_evidence(
    tmp_path: Path, text: str, status: str, kept: bool
) -> None:
    store = make_store(
        [utt("u-0001", 10.0, 12.0, text=text)], [], {"u-0001": []}, status={"u-0001": status}
    )
    run(store, tmp_path)
    assert [e["utteranceId"] for e in store.get_json(BUNDLE)["evidence"]] == (
        ["u-0001"] if kept else []
    )
    assert store.get_json(DETAIL)["utterancesWithoutEvent"] == ([] if kept else ["u-0001"])


def test_a_silent_video_and_a_video_with_nothing_seen_both_work_without_a_model_call(
    tmp_path: Path,
) -> None:
    for utterances, seen, want in (
        ([], [obs("v-0001", 5.0)], "visual"),
        ([utt("u-0001", 1.0, 2.0)], [], "spoken"),
    ):
        store, embedder = make_store(utterances, seen), FakeEmbedder()
        outcome = run(store, tmp_path, embedder)
        assert [e["provenance"] for e in store.get_json(BUNDLE)["alignment"]] == [want]
        assert (
            embedder.text_calls == []
            and outcome.detail == "1 cooking moment found, 0 both said and shown."
        )
    empty = make_store([], [])
    run(empty, tmp_path)
    assert empty.get_json(BUNDLE)["evidence"] == []


# --- retries and the cache
# --------------------------------------------------------------------------


def test_a_finished_stage_is_not_run_again(tmp_path: Path) -> None:
    store = simple()
    first = run(store, tmp_path)
    assert store.writes[-2:] == [DETAIL, BUNDLE] and first.artifact_keys == [DETAIL, BUNDLE]
    before, embedder = dict(store.objects), FakeEmbedder()
    again = run(store, tmp_path, embedder)
    assert store.objects == before and embedder.text_calls == [] and again.metrics["reused"] == 1.0


def test_a_rerun_hits_the_cache_and_gives_the_same_result(tmp_path: Path) -> None:
    store = fixture_store()
    run(store, tmp_path)
    before = store.objects.pop(BUNDLE), store.objects.pop(DETAIL)
    embedder = FakeEmbedder()
    outcome = run(store, tmp_path / "fresh", embedder)
    assert embedder.text_calls == [] and embedder.image_calls == []
    assert outcome.metrics["texts_embedded"] == outcome.metrics["images_embedded"] == 0.0
    assert (store.objects[BUNDLE], store.objects[DETAIL]) == before


def test_text_vectors_survive_a_failure_of_the_image_call(tmp_path: Path) -> None:
    class Throttled(FakeEmbedder):
        def embed_images(self, image_keys: list[str]) -> list[list[float]]:
            raise TimeoutError("throttled")

    store = simple()
    with pytest.raises(TimeoutError):  # the runner's retry policy needs to see this
        run(store, tmp_path, Throttled())
    assert store.exists(CACHE) and not store.exists(BUNDLE)
    embedder = FakeEmbedder()
    run(store, tmp_path, embedder)
    assert embedder.text_calls == [] and len(embedder.image_calls) == 1


def test_vectors_are_stored_batch_by_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FailsOnThird(FakeEmbedder):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            if len(self.text_calls) == 2:
                raise TimeoutError("read timed out")
            return super().embed_texts(texts)

    monkeypatch.setattr("backend.app.pipeline.alignment.stage.EMBED_BATCH", 2)
    store, whole = fixture_store(), FakeEmbedder()
    with pytest.raises(TimeoutError):
        run(store, tmp_path, FailsOnThird())
    outcome = run(store, tmp_path / "again", whole)
    smooth, alone = fixture_store(), FakeEmbedder()
    run(smooth, tmp_path / "smooth", alone)
    assert max(len(c) for c in alone.text_calls + alone.image_calls) == 2
    n = sum(len(c) for c in alone.text_calls)
    assert sum(len(c) for c in whole.text_calls) == outcome.metrics["texts_embedded"] == n - 4
    assert store.get_json(BUNDLE) == smooth.get_json(BUNDLE)


def test_another_embedding_model_does_not_reuse_the_vectors(tmp_path: Path) -> None:
    store = simple()
    run(store, tmp_path)
    del store.objects[BUNDLE]
    embedder = FakeEmbedder(dim=32)
    run(store, tmp_path, embedder, embedding_model_id="other")
    assert len(embedder.text_calls) == len(embedder.image_calls) == 1


@pytest.mark.parametrize("bad", ["missing_one", "nan", "empty", "mixed_sizes"])
def test_unusable_vectors_are_a_retryable_error_and_write_no_bundle(
    tmp_path: Path, bad: str
) -> None:
    class Broken(FakeEmbedder):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            good = super().embed_texts(texts)
            return {
                "missing_one": good[1:],
                "nan": [[float("nan")] * 4 for _ in texts],
                "empty": [[] for _ in texts],
                "mixed_sizes": [v[: i + 1] for i, v in enumerate(good)],
            }[bad]

    store = simple()
    with pytest.raises(StageError) as info:
        run(store, tmp_path, Broken())
    assert (info.value.code, info.value.retryable) == (
        "processing_failed",
        True,
    ) and not store.exists(BUNDLE)


def test_text_and_image_vectors_must_be_comparable(tmp_path: Path) -> None:
    image = {f"jobs/{JOB}/frames/{fid(10.5)}.jpg": np.ones(3).tolist()}
    with pytest.raises(StageError, match="failed") as info:
        run(simple(), tmp_path, FakeEmbedder(image_vectors=image))
    assert "different sizes" in str(info.value.log_detail)


# --- bad input
# -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key", [speech_normalized_key(JOB), observations_key(JOB), frames_key(JOB)]
)
def test_a_missing_input_is_a_retryable_error(tmp_path: Path, key: str) -> None:
    store = simple()
    del store.objects[key]
    with pytest.raises(StageError) as info:
        run(store, tmp_path)
    assert info.value.retryable and "missing" in str(info.value.log_detail)


def test_malformed_input_is_a_stage_error(tmp_path: Path) -> None:
    unknown_frame, twice, no_time = simple(), simple(), simple()
    unknown_frame.put_json(
        observations_key(JOB), [{**obs("v-0001", 10.5), "frameIds": ["f-999999"]}]
    )
    twice.put_json(observations_key(JOB), [obs("v-0001", 10.5), obs("v-0001", 10.5)])
    speech = no_time.get_json(speech_normalized_key(JOB))
    del speech["transcript"]["utterances"][0]["startS"]
    no_time.put_json(speech_normalized_key(JOB), speech)
    for store in (unknown_frame, twice, no_time):
        with pytest.raises(StageError) as info:
            run(store, tmp_path)
        assert "malformed" in str(info.value.log_detail)


def test_a_cancelled_job_calls_no_model_and_writes_nothing(tmp_path: Path) -> None:
    store, embedder = simple(), FakeEmbedder()
    writes = list(store.writes)
    with pytest.raises(StageCancelled):
        run(store, tmp_path, embedder, cancelled=lambda: True)
    assert embedder.text_calls == [] and store.writes == writes


def test_settings_that_make_no_sense_are_refused(tmp_path: Path) -> None:
    for kwargs in ({"pad_s": 0.0}, {"min_score": 0.0}):
        with pytest.raises(ValueError, match="positive"):
            run(simple(), tmp_path, **kwargs)


def test_metrics_the_user_text_and_alignment_json_hold_no_speech(tmp_path: Path) -> None:
    store = fixture_store()
    outcome = run(store, tmp_path)
    assert all(isinstance(v, float) for v in outcome.metrics.values())
    text = outcome.detail + json.dumps(store.get_json(DETAIL), ensure_ascii=False)
    for u in store.get_json(BUNDLE)["transcript"]["utterances"]:
        assert u["textOriginal"] not in text and u["translationEn"] not in text
