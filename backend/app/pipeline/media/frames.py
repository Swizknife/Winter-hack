"""The ``frames_coarse`` and ``frames_dense`` stages (docs/AI_PIPELINE.md §2.3, §2.4).

Rules that hold for every frame:
- Its time is the ``pts_time`` ffmpeg's ``showinfo`` logged for it, never index / fps. Its ID is
  ``f-{round(t*1000):06d}``. When two frames get one ID, the one from the earlier pass wins; passes
  run
  coarse → scene → motion → dense.
- Blurry frames (variance of the Laplacian below ``BLUR_THRESHOLD``) are dropped. Of two
  near-duplicates (pHash Hamming distance ≤ 6, within 1 s of each other), the less sharp one is
  dropped.
- frames_dense caps the total at ``MAX_FRAMES_TOTAL``, keeping utterance-window (dense) frames
  first, then motion, scene and coarse. When only part of a group fits, the frames kept are spread
  evenly over time.

frames_coarse writes ``artifacts/frames_coarse.json`` (M3-internal) and the JPEGs; frames_dense
writes the final ``artifacts/frames.json`` (``Frame[]``) that the later stages read. Each stage
writes its JSON last, so an existing
JSON means the stage finished.
"""

from __future__ import annotations

import time
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.app.contracts.models import Frame
from backend.app.pipeline.config import (
    BLUR_THRESHOLD,
    COARSE_INTERVAL_S,
    DEDUPE_WINDOW_S,
    DENSE_INTERVAL_S,
    DENSE_PAD_S,
    FFMPEG_TIMEOUT_S,
    MAX_FRAMES_TOTAL,
    MOTION_MATCH_S,
    PHASH_MAX_DISTANCE,
    SCENE_THRESHOLD,
)
from backend.app.pipeline.context import StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import (
    frame_key,
    frames_coarse_key,
    frames_key,
    normalized_key,
    transcript_key,
)
from backend.app.pipeline.lexicon.loader import Lexicon, load_lexicon
from backend.app.pipeline.media.ffmpeg import (
    Extracted,
    Runner,
    ToolError,
    coarse_select,
    extract_frames,
    scene_select,
    subprocess_runner,
    times_select,
    windows_select,
)
from backend.app.pipeline.media.motion import (
    MotionSampler,
    MotionUnavailable,
    motion_peaks,
    sample_motion,
)
from backend.app.pipeline.media.normalize import MediaStore, tool_failure
from backend.app.pipeline.media.probe import probe
from backend.app.pipeline.media.quality import (
    hamming,
    laplacian_variance,
    load_gray,
    phash,
    phash_hex,
)
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.schemas.media import CoarseFrame, CoarseFrames, Sampling
from backend.app.pipeline.speech.numerals import find_quantities

PRIORITY: tuple[Sampling, ...] = ("dense", "motion", "scene", "coarse")  # kept first under the cap


def frame_id(t_s: float) -> str:
    return f"f-{round(t_s * 1000):06d}"


@dataclass
class Candidate:
    id: str
    t_s: float
    sampling: Sampling
    sharpness: float
    phash: int
    width: int
    height: int
    path: Path | None  # None: uploaded by an earlier stage


def measure(extracted: Sequence[Extracted], sampling: Sampling) -> list[Candidate]:
    out: list[Candidate] = []
    for item in extracted:
        gray, (width, height) = load_gray(item.path)
        out.append(
            Candidate(
                frame_id(item.t_s),
                item.t_s,
                sampling,
                laplacian_variance(gray),
                phash(gray),
                width,
                height,
                item.path,
            )
        )
    return out


@dataclass
class Selection:
    kept: list[Candidate]
    dropped: Counter[str] = field(default_factory=Counter)  # collision, blurry, duplicate, cap


def _spread(items: list[Candidate], k: int) -> list[Candidate]:
    """``k`` of ``items`` (sorted by time), evenly spaced; both ends kept when k ≥ 2."""
    if k <= 0:
        return []
    if k >= len(items):
        return items
    if k == 1:
        return [items[len(items) // 2]]
    return [items[round(i * (len(items) - 1) / (k - 1))] for i in range(k)]


def cap_frames(frames: list[Candidate], cap: int) -> list[Candidate]:
    room = cap
    kept: list[Candidate] = []
    for sampling in PRIORITY:
        group = sorted((c for c in frames if c.sampling == sampling), key=lambda c: c.t_s)
        chosen = _spread(group, room)
        kept += chosen
        room -= len(chosen)
    return sorted(kept, key=lambda c: c.t_s)


def select_frames(
    candidates: Sequence[Candidate],
    *,
    blur_threshold: float = BLUR_THRESHOLD,
    max_distance: int = PHASH_MAX_DISTANCE,
    window_s: float = DEDUPE_WINDOW_S,
    cap: int | None = None,
) -> Selection:
    """Apply the ID, blur, near-duplicate and cap rules to ``candidates`` (given in pass order)."""
    sel = Selection([])
    seen: set[str] = set()
    sharp: list[Candidate] = []
    for c in candidates:
        if c.id in seen:
            sel.dropped["collision"] += 1
        elif c.sharpness < blur_threshold:
            seen.add(c.id)
            sel.dropped["blurry"] += 1
        else:
            seen.add(c.id)
            sharp.append(c)

    times: list[float] = []
    by_time: list[Candidate] = []
    # Sharpness is compared at the 0.1 precision frames_coarse.json stores, so equal images tie and
    # the earlier wins.
    for c in sorted(sharp, key=lambda c: (-round(c.sharpness, 1), c.t_s)):
        lo, hi = bisect_left(times, c.t_s - window_s), bisect_right(times, c.t_s + window_s)
        if any(hamming(k.phash, c.phash) <= max_distance for k in by_time[lo:hi]):
            sel.dropped["duplicate"] += 1
            continue
        i = bisect_right(times, c.t_s)
        times.insert(i, c.t_s)
        by_time.insert(i, c)

    kept = by_time
    if cap is not None and len(kept) > cap:
        sel.dropped["cap"] += len(kept) - cap
        kept = cap_frames(kept, cap)
    sel.kept = kept
    return sel


def _record(job_id: str, c: Candidate) -> dict[str, Any]:
    return {
        "id": c.id,
        "t_s": c.t_s,
        "s3_key": frame_key(job_id, c.id),
        "width": c.width,
        "height": c.height,
        "sampling": c.sampling,
        "sharpness": round(c.sharpness, 1),
    }


def _upload(store: MediaStore, job_id: str, frames: Sequence[Candidate]) -> list[str]:
    keys: list[str] = []
    for c in frames:
        if c.path is not None:
            store.put_file(frame_key(job_id, c.id), c.path, "image/jpeg")
            keys.append(frame_key(job_id, c.id))
    return keys


def _metrics(
    sel: Selection, began: float, clock: Callable[[], float], **extra: float
) -> dict[str, float]:
    counts = Counter(c.sampling for c in sel.kept)
    out = {
        "frames": float(len(sel.kept)),
        **{f"frames_{s}": float(counts[s]) for s in PRIORITY},
        **{
            f"dropped_{k}": float(sel.dropped[k])
            for k in ("collision", "blurry", "duplicate", "cap")
        },
    }
    return {**out, **extra, "latency_s": round(clock() - began, 3)}


def _missing(what: str) -> StageError:
    return StageError(
        "processing_failed",
        True,
        "Finding frames failed. Please try again.",
        log_detail=f"{what} missing or malformed",
    )


# --- frames_coarse --------------------------------------------------------------------------------


def extract_coarse_frames(
    job_id: str,
    *,
    store: MediaStore,
    workdir: Path,
    runner: Runner = subprocess_runner,
    motion_sampler: MotionSampler = sample_motion,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    timeout_s: float = FFMPEG_TIMEOUT_S,
    blur_threshold: float = BLUR_THRESHOLD,
    events: bool = True,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """The whole ``frames_coarse`` stage: coarse, scene and motion candidates, filtered, no cap
    yet. Without ``events`` (SAMPLING=coarse, to compare with) only the frames every 2 s."""
    key = frames_coarse_key(job_id)
    if store.exists(key):
        done = CoarseFrames.model_validate(store.get_json(key))
        return StageOutcome(
            [key],
            f"{len(done.frames)} frames picked from the video.",
            {"reused": 1.0, "frames": float(len(done.frames))},
        )
    if not store.exists(normalized_key(job_id)):
        raise _missing("normalized.mp4")
    began = clock()
    workdir.mkdir(parents=True, exist_ok=True)
    video = workdir / "frames_coarse_input.mp4"
    store.download(normalized_key(job_id), video)
    out_dir = workdir / "frames_coarse"

    def extract(select: str, prefix: str, sampling: Sampling) -> list[Candidate]:
        if cancelled():
            raise StageCancelled()
        try:
            found = extract_frames(
                video, select, out_dir, prefix, runner, timeout=timeout_s, ffmpeg=ffmpeg
            )
        except ToolError as exc:
            raise tool_failure(exc, decoding=False) from exc
        return measure(found, sampling)

    try:
        info = probe(video, runner, ffprobe=ffprobe)
    except ToolError as exc:
        raise tool_failure(exc, decoding=False) from exc
    if info.video is None:
        raise _missing("video stream of normalized.mp4")
    coarse = extract(coarse_select(COARSE_INTERVAL_S), "c", "coarse")
    if not coarse:  # this pass always takes the first frame, so the video has no frame that decodes
        raise StageError(
            "processing_failed",
            True,
            "Preparing the video failed. Please try again.",
            log_detail="normalized.mp4 gave no frames",
        )
    scene = extract(scene_select(SCENE_THRESHOLD), "s", "scene") if events else []

    motion_unavailable = 0.0
    try:
        peaks = motion_peaks(motion_sampler(video)) if events else []
    except MotionUnavailable:
        peaks, motion_unavailable = [], 1.0
    offset = info.video.start_s - info.start_s
    times = [round(t + offset, 6) for t in peaks]
    motion = extract(times_select(times, MOTION_MATCH_S), "m", "motion") if times else []

    sel = select_frames(coarse + scene + motion, blur_threshold=blur_threshold)
    keys = _upload(store, job_id, sel.kept)
    record = CoarseFrames(
        job_id=job_id,
        duration_s=round(info.duration_s, 3),
        frames=[
            CoarseFrame.model_validate({**_record(job_id, c), "phash": phash_hex(c.phash)})
            for c in sel.kept
        ],
    )
    store.put_json(key, record.wire())
    return StageOutcome(
        keys + [key],
        f"{len(sel.kept)} frames picked from the video.",
        _metrics(
            sel,
            began,
            clock,
            candidates_coarse=float(len(coarse)),
            candidates_scene=float(len(scene)),
            candidates_motion=float(len(motion)),
            motion_peaks=float(len(times)),
            motion_unmatched=float(max(0, len(times) - len(motion))),
            motion_unavailable=motion_unavailable,
        ),
    )


# --- frames_dense ---------------------------------------------------------------------------------


def mention_windows(
    utterances: Sequence[dict[str, Any]],
    lexicon: Lexicon,
    duration_s: float,
    *,
    pad_s: float = DENSE_PAD_S,
) -> list[tuple[float, float]]:
    """Merged ``[start − pad, end + pad]`` windows (inside the video) of utterances that mention an
    ingredient (exact lexicon match) or a quantity / time (numerals.py), found in ``textOriginal``
    before any model runs.

    The lexicon has no action words yet, so action-only sentences get no window.
    """
    spans: list[tuple[float, float]] = []
    for u in utterances:
        text = u["textOriginal"]
        if lexicon.find_in_text(text) or find_quantities(text):
            start, end = (
                max(0.0, float(u["startS"]) - pad_s),
                min(duration_s, float(u["endS"]) + pad_s),
            )
            if end > start:
                spans.append((round(start, 3), round(end, 3)))
    merged: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _utterances(transcript: Any) -> list[dict[str, Any]]:
    try:
        items = transcript["utterances"]
        for u in items:
            if not (isinstance(u["textOriginal"], str) and float(u["startS"]) <= float(u["endS"])):
                raise ValueError
        return list(items)
    except (KeyError, TypeError, ValueError) as exc:
        raise _missing("transcript.json") from exc


def extract_dense_frames(
    job_id: str,
    *,
    store: MediaStore,
    workdir: Path,
    lexicon: Lexicon | None = None,
    runner: Runner = subprocess_runner,
    ffmpeg: str = "ffmpeg",
    timeout_s: float = FFMPEG_TIMEOUT_S,
    blur_threshold: float = BLUR_THRESHOLD,
    max_frames_total: int = MAX_FRAMES_TOTAL,
    events: bool = True,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """The whole ``frames_dense`` stage: utterance-window frames, the shared filters, the cap,
    ``frames.json``. Without ``events`` (SAMPLING=coarse) it adds no frames of its own."""
    key = frames_key(job_id)
    if store.exists(key):
        done = store.get_json(key)
        return StageOutcome(
            [key],
            f"{len(done)} frames ready for analysis.",
            {"reused": 1.0, "frames": float(len(done))},
        )
    if max_frames_total < 1:
        raise ValueError("max_frames_total must be at least 1")
    began = clock()
    if not store.exists(frames_coarse_key(job_id)):
        raise _missing("frames_coarse.json")
    try:
        coarse = CoarseFrames.model_validate(store.get_json(frames_coarse_key(job_id)))
    except ValidationError as exc:
        raise _missing("frames_coarse.json") from exc
    if not store.exists(transcript_key(job_id)):
        raise _missing("transcript.json")
    utterances = _utterances(store.get_json(transcript_key(job_id)))
    windows = (
        mention_windows(utterances, lexicon or load_lexicon(), coarse.duration_s) if events else []
    )

    existing = [
        Candidate(
            f.id, f.t_s, f.sampling, f.sharpness or 0.0, int(f.phash, 16), f.width, f.height, None
        )
        for f in coarse.frames
    ]
    dense: list[Candidate] = []
    if windows:
        if cancelled():
            raise StageCancelled()
        workdir.mkdir(parents=True, exist_ok=True)
        video = workdir / "frames_dense_input.mp4"
        store.download(normalized_key(job_id), video)
        try:
            found = extract_frames(
                video,
                windows_select(windows, DENSE_INTERVAL_S),
                workdir / "frames_dense",
                "d",
                runner,
                timeout=timeout_s,
                ffmpeg=ffmpeg,
            )
        except ToolError as exc:
            raise tool_failure(exc, decoding=False) from exc
        dense = measure(found, "dense")

    sel = select_frames(existing + dense, blur_threshold=blur_threshold, cap=max_frames_total)
    keys = _upload(store, job_id, sel.kept)
    frames = [wire(Frame.model_validate(_record(job_id, c))) for c in sel.kept]
    store.put_json(key, frames)
    detail = f"{len(frames)} frames ready for analysis."
    if sel.dropped["cap"]:
        detail = (
            f"{len(frames)} frames ready for analysis (the most useful of "
            f"{len(frames) + sel.dropped['cap']})."
        )
    return StageOutcome(
        keys + [key],
        detail,
        _metrics(
            sel,
            began,
            clock,
            windows=float(len(windows)),
            window_s=round(sum(b - a for a, b in windows), 3),
            candidates_dense=float(len(dense)),
        ),
    )
