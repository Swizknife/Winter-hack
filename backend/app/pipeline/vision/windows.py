"""Evidence windows for the vision stage (docs/AI_PIPELINE.md §2.6).

- One window per utterance: ``[start - ALIGN_PAD_S, end + ALIGN_PAD_S]`` (never before 0).
- Plus one window per cluster of scene or motion frames that no utterance window covers. A cluster
  is frames at most ``ALIGN_PAD_S`` apart, and its window is padded the same way. These are the
  visual-only candidates, such as milk
  poured without a word.
- Overlapping (or touching) windows are merged.
- Each window shows at most ``MAX_FRAMES_PER_CALL`` frames: the sharpest ones, spread across the
  window.
- ``split_overflow`` (off by default, so the md's rule stands): a window with more than
  ``MAX_FRAMES_PER_CALL`` frames is cut into consecutive windows that show every frame, instead of
  being sampled down. A merged stretch of chatter can hold the frames frames_dense paid for around
  one mention, and sampling may leave out the one that
  shows it.
- An empty window is widened once, to ``WIDEN_PAD_S``. If it is still empty it is flagged
  ``no_visual_evidence``.
- Beyond the md: when the transcript has no utterance at all (a silent video), nothing would make a
  window, so the kept frames are cut into consecutive visual-only windows instead (TESTING.md: a
  silent video still gets visual steps).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from backend.app.pipeline.config import ALIGN_PAD_S, MAX_FRAMES_PER_CALL, WIDEN_PAD_S
from backend.app.pipeline.schemas.vision import WindowKind

VISUAL_SAMPLING = ("scene", "motion")


@dataclass(frozen=True)
class SourceFrame:
    id: str
    t_s: float
    s3_key: str
    sampling: str
    sharpness: float


@dataclass(frozen=True)
class Window:
    id: str  # w-01, in time order
    start_s: float
    end_s: float
    kind: WindowKind
    utterance_ids: tuple[str, ...]
    frames: tuple[
        SourceFrame, ...
    ]  # what the model is shown, in time order; empty means no_visual_evidence
    widened: bool


def frame_caption(frame_id: str, t_s: float) -> str:
    """The text that precedes each image in a call (AI_PIPELINE §2.6)."""
    return f"Frame {frame_id} at {t_s:.3f}s"


def parse_frames(raw: Sequence[Mapping[str, Any]]) -> list[SourceFrame]:
    """``frames.json`` entries as ``SourceFrame``s in time order. Raises ``KeyError`` or
    ``ValueError`` if malformed."""
    frames = [
        SourceFrame(
            str(f["id"]),
            float(f["tS"]),
            str(f["s3Key"]),
            str(f["sampling"]),
            float(f["sharpness"]) if f.get("sharpness") is not None else 0.0,
        )
        for f in raw
    ]
    if len({f.id for f in frames}) != len(frames):
        raise ValueError("duplicate frame ids")
    return sorted(frames, key=lambda f: (f.t_s, f.id))


def pick_frames(
    frames: Sequence[SourceFrame], start_s: float, end_s: float, k: int
) -> list[SourceFrame]:
    """At most ``k`` frames of ``start_s ≤ t ≤ end_s``: the sharpest of each of ``k`` equal time
    slots, then, if some slots were empty, the sharpest of the rest. Time order. Ties go to the
    earlier frame."""
    inside = [f for f in frames if start_s <= f.t_s <= end_s]
    if k <= 0:
        return []
    if len(inside) <= k:
        return inside
    width = (end_s - start_s) / k
    slots: dict[int, SourceFrame] = {}
    for f in inside:
        slot = min(int((f.t_s - start_s) / width), k - 1) if width > 0 else 0
        best = slots.get(slot)
        if best is None or f.sharpness > best.sharpness:
            slots[slot] = f
    chosen = list(slots.values())
    if len(chosen) < k:
        rest = sorted((f for f in inside if f not in chosen), key=lambda f: (-f.sharpness, f.t_s))
        chosen += rest[: k - len(chosen)]
    return sorted(chosen, key=lambda f: (f.t_s, f.id))


def _speech_spans(
    utterances: Sequence[Mapping[str, Any]], pad: float
) -> list[tuple[float, float, str]]:
    return [
        (max(0.0, float(u["startS"]) - pad), float(u["endS"]) + pad, str(u["id"]))
        for u in utterances
    ]


def _clusters(times: Sequence[float], gap: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for t in sorted(times):
        if out and t - out[-1][1] <= gap:
            out[-1] = (out[-1][0], t)
        else:
            out.append((t, t))
    return out


def build_windows(
    utterances: Sequence[Mapping[str, Any]],
    frames: Sequence[SourceFrame],
    *,
    pad_s: float = ALIGN_PAD_S,
    widen_pad_s: float = WIDEN_PAD_S,
    max_frames: int = MAX_FRAMES_PER_CALL,
    split_overflow: bool = False,
) -> list[Window]:
    ordered = sorted(frames, key=lambda f: (f.t_s, f.id))
    if not utterances:
        return _tiles(ordered, max_frames)
    speech = _speech_spans(utterances, pad_s)
    parts: list[tuple[float, float, WindowKind, tuple[str, ...]]] = [
        (a, b, "speech", (uid,)) for a, b, uid in speech
    ]
    uncovered = [
        f.t_s
        for f in ordered
        if f.sampling in VISUAL_SAMPLING and not any(a <= f.t_s <= b for a, b, _ in speech)
    ]
    parts += [
        (max(0.0, first - pad_s), last + pad_s, "visual_only", ())
        for first, last in _clusters(uncovered, pad_s)
    ]
    parts.sort(key=lambda p: (p[0], p[1]))

    merged: list[tuple[float, float, WindowKind, tuple[str, ...]]] = []
    for a, b, kind, uids in parts:
        if merged and a <= merged[-1][1]:
            pa, pb, pkind, puids = merged[-1]
            merged[-1] = (
                pa,
                max(pb, b),
                "speech" if "speech" in (pkind, kind) else "visual_only",
                puids + uids,
            )
        else:
            merged.append((a, b, kind, uids))

    spans = {uid: (a, b) for a, b, uid in speech}
    ranges: list[
        tuple[float, float, WindowKind, tuple[str, ...], tuple[SourceFrame, ...], bool]
    ] = []
    for a, b, kind, uids in merged:
        inside = [f for f in ordered if a <= f.t_s <= b]
        if split_overflow and len(inside) > max_frames > 0:
            ranges += _split(a, b, kind, uids, inside, max_frames, spans)
            continue
        shown = pick_frames(ordered, a, b, max_frames)
        widened = False
        if not shown:
            widened = True
            a, b = max(0.0, a - (widen_pad_s - pad_s)), b + (widen_pad_s - pad_s)
            shown = pick_frames(ordered, a, b, max_frames)
        ranges.append((a, b, kind, uids, tuple(shown), widened))
    return [
        Window(f"w-{i:02d}", round(a, 3), round(b, 3), kind, uids, shown, widened)
        for i, (a, b, kind, uids, shown, widened) in enumerate(ranges, start=1)
    ]


def _split(
    a: float,
    b: float,
    kind: WindowKind,
    uids: tuple[str, ...],
    inside: Sequence[SourceFrame],
    max_frames: int,
    spans: Mapping[str, tuple[float, float]],
) -> list[tuple[float, float, WindowKind, tuple[str, ...], tuple[SourceFrame, ...], bool]]:
    """Consecutive chunks of nearly equal size, none above ``max_frames``. Boundaries lie between
    two frames."""
    chunks = -(-len(inside) // max_frames)
    size = -(-len(inside) // chunks)
    parts = [tuple(inside[i : i + size]) for i in range(0, len(inside), size)]
    out = []
    for n, part in enumerate(parts):
        start = a if n == 0 else (parts[n - 1][-1].t_s + part[0].t_s) / 2
        end = b if n == len(parts) - 1 else (part[-1].t_s + parts[n + 1][0].t_s) / 2
        own = tuple(u for u in uids if spans[u][0] <= end and spans[u][1] >= start)
        out.append((start, end, kind, own, part, False))
    return out


def _tiles(ordered: Sequence[SourceFrame], max_frames: int) -> list[Window]:
    size = max(1, max_frames)
    windows: list[Window] = []
    for i in range(0, len(ordered), size):
        chunk = tuple(ordered[i : i + size])
        windows.append(
            Window(
                f"w-{len(windows) + 1:02d}",
                chunk[0].t_s,
                chunk[-1].t_s,
                "visual_only",
                (),
                chunk,
                False,
            )
        )
    return windows
