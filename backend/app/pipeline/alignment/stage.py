"""The ``align`` stage body (docs/AI_PIPELINE.md §2.7): score, match, group, number the evidence,
write the bundle.

Reads ``speech_normalized.json``, ``observations.json`` and ``frames.json``. Writes
``embeddings.npz`` (right after each batch of new vectors, so a failure later does not lose what was
paid for), then ``alignment.json``, then ``evidence_bundle.json``: the last one existing means the
stage is done. Logs and metrics carry counts only.

An utterance has cooking content when speech_normalize found a mention in it. Two cases are kept as
well, so nothing that was said disappears without a trace: one that was not analyzed (the call
limit, or an answer the code rejected), and one where the model found nothing but numerals.py finds
an amount or the lexicon an ingredient.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from pydantic import ValidationError

from backend.app.contracts.enums import Provenance
from backend.app.contracts.models import EvidenceBundle, Frame, Transcript, VisualObservation
from backend.app.pipeline.alignment.align import Scored, group, match
from backend.app.pipeline.alignment.evidence import build_events, build_evidence
from backend.app.pipeline.alignment.score import (
    Parts,
    Seen,
    Speech,
    combine,
    cosine,
    ingredient_conflict,
    lexicon_match,
    temporal,
)
from backend.app.pipeline.alignment.weights import Weights, load_weights
from backend.app.pipeline.config import ALIGN_MIN_SCORE, ALIGN_PAD_S, EMBED_BATCH
from backend.app.pipeline.context import StageCancelled, StageError, StageOutcome
from backend.app.pipeline.embeddings.cache import CacheStore, EmbeddingCache, Vector, entry_key
from backend.app.pipeline.embeddings.ports import Embedder
from backend.app.pipeline.keys import (
    alignment_key,
    embeddings_key,
    evidence_bundle_key,
    frames_key,
    observations_key,
)
from backend.app.pipeline.lexicon.loader import Lexicon, default_lexicon
from backend.app.pipeline.schemas.alignment import (
    Alignment,
    AlignMode,
    Components,
    PairScore,
    WeightsRecord,
)
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.speech.normalize_llm import speech_normalized_key
from backend.app.pipeline.speech.numerals import find_quantities

FAILED = "Matching the speech with the video failed. You can retry."


class AlignStore(CacheStore, Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) this stage uses."""

    def get_json(self, key: str) -> Any: ...
    def put_json(self, key: str, obj: Any) -> None: ...


def _failure(detail: str) -> StageError:
    return StageError("processing_failed", True, FAILED, log_detail=f"align: {detail}")


# --- inputs --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Inputs:
    transcript: dict[str, Any]
    frames: list[dict[str, Any]]
    observations: list[dict[str, Any]]
    speech: list[Speech]  # in time order
    seen: list[Seen]  # in time order


def _speech(u: dict[str, Any], item: dict[str, Any] | None, lexicon: Lexicon) -> Speech:
    mentions = item["mentions"] if item is not None else []
    analyzed = item is not None and item["status"] == "ok"
    text = next(
        (
            t
            for t in (u.get("translationEn"), u.get("textCorrected"), u["textOriginal"])
            if isinstance(t, str) and t.strip()
        ),
        "",
    )
    missed = bool(find_quantities(u["textOriginal"]) or lexicon.find_in_text(u["textOriginal"]))
    return Speech(
        id=str(u["id"]),
        start_s=float(u["startS"]),
        end_s=float(u["endS"]),
        text=text,
        lexicon_ids=frozenset(
            m["lexiconId"] for m in mentions if m["kind"] == "ingredient" and m.get("lexiconId")
        ),
        has_content=bool(mentions) or not analyzed or missed,
        confidence=None if u.get("confidence") is None else float(u["confidence"]),
        text_original=str(u["textOriginal"]),
        translation_en=u.get("translationEn"),
    )


def _seen(o: dict[str, Any], frames: dict[str, dict[str, Any]]) -> Seen:
    best = min(
        (frames[f] for f in o["frameIds"]),
        key=lambda f: (-float(f.get("sharpness") or 0.0), float(f["tS"])),
    )
    return Seen(
        id=str(o["id"]),
        start_s=float(o["startS"]),
        end_s=float(o["endS"]),
        kind=str(o["kind"]),
        lexicon_id=o.get("lexiconId"),
        description=str(o["description"]),
        confidence=float(o["confidence"]),
        frame_id=str(best["id"]),
        frame_key=str(best["s3Key"]),
        frame_t_s=float(best["tS"]),
    )


def _read_inputs(job_id: str, store: AlignStore, lexicon: Lexicon) -> _Inputs:
    for key in (speech_normalized_key(job_id), observations_key(job_id), frames_key(job_id)):
        if not store.exists(key):
            raise _failure(f"{key.rsplit('/', 1)[-1]} missing")
    try:
        normalized = store.get_json(speech_normalized_key(job_id))
        transcript = dict(normalized["transcript"])
        items = {item["utteranceId"]: item for item in normalized["items"]}
        frames = list(store.get_json(frames_key(job_id)))
        by_id = {str(f["id"]): f for f in frames}
        observations = list(store.get_json(observations_key(job_id)))
        speech = [_speech(u, items.get(u["id"]), lexicon) for u in transcript["utterances"]]
        seen = [_seen(o, by_id) for o in observations]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise _failure(f"malformed input ({type(exc).__name__})") from exc
    if len({u.id for u in speech}) != len(speech) or len({o.id for o in seen}) != len(seen):
        raise _failure("malformed input (duplicate ids)")
    return _Inputs(
        transcript,
        frames,
        observations,
        sorted(speech, key=lambda u: (u.start_s, u.id)),
        sorted(seen, key=lambda o: (o.start_s, o.id)),
    )


# --- embeddings ----------------------------------------------------------------------------------


def _embed(
    contents: Sequence[str],
    kind: str,
    model_id: str,
    cache: EmbeddingCache,
    call: Callable[[list[str]], list[list[float]]],
    save: Callable[[], None],
    cancelled: Callable[[], bool],
) -> tuple[dict[str, Vector], int]:
    """(a vector for each of ``contents``, how many of them were not in the cache). New ones are
    asked for in batches, and each batch is stored before the next one is paid for."""
    vectors: dict[str, Vector] = {}
    missing: list[str] = []
    for content in dict.fromkeys(contents):
        known = cache.get(entry_key(model_id, kind, content))
        if known is None:
            missing.append(content)
        else:
            vectors[content] = known
    for start in range(0, len(missing), EMBED_BATCH):
        if cancelled():
            raise StageCancelled()
        batch = missing[start : start + EMBED_BATCH]
        answer = call(batch)
        if len(answer) != len(batch):
            raise _failure(f"embedder returned {len(answer)} {kind} vectors for {len(batch)}")
        for content, raw in zip(batch, answer, strict=True):
            vector = np.asarray(raw, dtype=np.float64)
            if vector.ndim != 1 or vector.size == 0 or not np.isfinite(vector).all():
                raise _failure(f"embedder returned an unusable {kind} vector")
            vectors[content] = vector
            cache.put(entry_key(model_id, kind, content), vector)
        save()
    if len({v.size for v in vectors.values()}) > 1:
        raise _failure(f"embedder returned {kind} vectors of different sizes")
    return vectors, len(missing)


# --- the stage -----------------------------------------------------------------------------------


def align_job_evidence(
    job_id: str,
    *,
    store: AlignStore,
    embedder: Embedder,
    embedding_model_id: str,
    workdir: Path,
    lexicon: Lexicon | None = None,
    mode: AlignMode = "hybrid",
    weights: Weights | None = None,
    pictures: bool = True,
    pad_s: float = ALIGN_PAD_S,
    min_score: float = ALIGN_MIN_SCORE,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """Run ``align`` for one job. Idempotent: an existing ``evidence_bundle.json`` is returned
    without any call.

    ``embedding_model_id`` is part of every cache key, so vectors of two models are never
    compared. ``pictures``: whether the embedder can read a frame as well as a text."""
    out_key, detail_key = evidence_bundle_key(job_id), alignment_key(job_id)
    if store.exists(out_key):
        done = store.get_json(out_key)
        return StageOutcome(
            [detail_key, out_key] if store.exists(detail_key) else [out_key],
            "Speech and video already matched.",
            {
                "reused": 1.0,
                "events": float(len(done["alignment"])),
                "evidence_items": float(len(done["evidence"])),
            },
        )
    if pad_s <= 0 or min_score <= 0:
        raise ValueError("pad_s and min_score must be positive")
    started = clock()
    weights = weights or load_weights()
    if not pictures:
        weights = weights.without_pictures()
    data = _read_inputs(job_id, store, lexicon or default_lexicon())
    candidates = [
        (u, o, t)
        for u in data.speech
        for o in data.seen
        if (t := temporal(u, o, pad_s)) is not None
    ]

    text_vec: dict[str, Vector] = {}
    image_vec: dict[str, Vector] = {}
    new_texts = new_images = 0
    if mode == "hybrid" and candidates:
        cache = EmbeddingCache.load(store, embeddings_key(job_id), workdir)

        def save() -> None:
            cache.save(store, embeddings_key(job_id), workdir)

        texts = [t for u, o, _ in candidates for t in (u.text, o.description) if t.strip()]
        text_vec, new_texts = _embed(
            texts, "text", embedding_model_id, cache, embedder.embed_texts, save, cancelled
        )
        image_vec, new_images = _embed(
            [o.frame_key for _, o, _ in candidates] if pictures else [],
            "image",
            embedding_model_id,
            cache,
            embedder.embed_images,
            save,
            cancelled,
        )
        if len({v.size for v in [*text_vec.values(), *image_vec.values()]}) > 1:
            raise _failure("text and image vectors have different sizes")

    scored: list[Scored] = []
    for u, o, t in candidates:
        said = text_vec.get(u.text)
        parts = Parts(
            t,
            cosine(said, text_vec.get(o.description)),
            cosine(said, image_vec.get(o.frame_key)),
            lexicon_match(u, o),
        )
        scored.append(Scored(u, o, parts, combine(weights, mode, parts)))
    matched = match(scored, min_score)
    pairs = {(p.u.id, p.o.id) for p in matched}
    grouping = group(data.speech, data.seen, scored, matched, pad_s, min_score)
    evidence, by_u, by_f, by_o = build_evidence(data.speech, data.seen, grouping.events)
    events = build_events(grouping.events, data.speech, data.seen, by_u, by_f, by_o)

    alignment = Alignment(
        job_id=job_id,
        mode=mode,
        pad_s=pad_s,
        min_score=min_score,
        weights=WeightsRecord(
            version=weights.version,
            w_t=weights.w_t,
            w_s=weights.w_s,
            w_x=weights.w_x,
            w_l=weights.w_l,
        ),
        pairs=[
            PairScore(
                utterance_id=p.u.id,
                observation_id=p.o.id,
                score=p.score,
                matched=(p.u.id, p.o.id) in pairs,
                ingredient_conflict=ingredient_conflict(p.u, p.o),
                components=Components(
                    temporal=round(p.parts.temporal, 6),
                    text_text=round(p.parts.text_text, 6),
                    cross_modal=round(p.parts.cross_modal, 6),
                    lexicon=p.parts.lexicon,
                ),
            )
            for p in scored
        ],
        events=events,
        companions=grouping.companions,
        utterances_without_event=grouping.utterances_without_event,
        observations_without_event=grouping.observations_without_event,
    )
    try:
        bundle = EvidenceBundle(
            job_id=job_id,
            transcript=Transcript.model_validate(data.transcript),
            frames=[Frame.model_validate(f) for f in data.frames],
            observations=[VisualObservation.model_validate(o) for o in data.observations],
            evidence=evidence,
            alignment=events,
        )
    except ValidationError as exc:
        raise _failure("malformed input (not the contract's shape)") from exc
    if cancelled():
        raise StageCancelled()
    store.put_json(detail_key, alignment.wire())
    store.put_json(out_key, wire(bundle))

    kinds = [e.provenance for e in events]
    both = kinds.count(Provenance.SPOKEN_AND_VISUAL)
    metrics = {
        "utterances": float(len(data.speech)),
        "observations": float(len(data.seen)),
        "pairs_candidate": float(len(scored)),
        "pairs_matched": float(len(matched)),
        "pairs_matched_ingredient_conflict": float(
            sum(ingredient_conflict(p.u, p.o) for p in matched)
        ),
        "companions": float(len(grouping.companions)),
        "events": float(len(events)),
        "events_spoken": float(kinds.count(Provenance.SPOKEN)),
        "events_visual": float(kinds.count(Provenance.VISUAL)),
        "events_spoken_and_visual": float(both),
        "utterances_without_event": float(len(grouping.utterances_without_event)),
        "observations_without_event": float(len(grouping.observations_without_event)),
        "evidence_items": float(len(evidence)),
        "texts_embedded": float(new_texts),
        "images_embedded": float(new_images),
        "latency_s": round(clock() - started, 3),
    }
    detail = (
        f"{len(events)} cooking moment{'' if len(events) == 1 else 's'} found, {both} "
        "both said and shown."
    )
    return StageOutcome([detail_key, out_key], detail, metrics)
