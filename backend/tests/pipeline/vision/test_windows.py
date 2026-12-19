"""vision/windows.py (docs/AI_PIPELINE.md §2.6 "Windows"), on small synthetic transcripts and on the
fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from visionkit import frame, utterance

from backend.app.pipeline.vision.windows import (
    SourceFrame,
    build_windows,
    frame_caption,
    parse_frames,
    pick_frames,
)

FIXTURES = Path(__file__).resolve().parents[4] / "contracts" / "fixtures" / "gajar_ka_halwa"


def frames_of(*specs: tuple[float, str, float] | float) -> list[SourceFrame]:
    raw = [frame(s) if isinstance(s, float | int) else frame(s[0], s[1], s[2]) for s in specs]
    return parse_frames(raw)


def ids(window: Any) -> list[str]:
    return [f.id for f in window.frames]


def test_one_window_per_utterance_padded_by_three_seconds_and_never_before_zero() -> None:
    frames = frames_of(1.0, 5.0, 9.0, 14.0)
    windows = build_windows(
        [utterance("u-0001", 1.0, 2.0), utterance("u-0002", 10.0, 12.0)], frames
    )
    assert [(w.id, w.start_s, w.end_s, w.kind) for w in windows] == [
        ("w-01", 0.0, 5.0, "speech"),
        ("w-02", 7.0, 15.0, "speech"),
    ]
    assert [ids(w) for w in windows] == [["f-001000", "f-005000"], ["f-009000", "f-014000"]]


def test_overlapping_and_touching_windows_are_merged_but_a_gap_is_not() -> None:
    frames = frames_of(2.0, 12.0, 30.0)
    overlap = build_windows(
        [utterance("u-0001", 5.0, 6.0), utterance("u-0002", 10.0, 11.0)], frames
    )
    assert [(w.start_s, w.end_s, w.utterance_ids) for w in overlap] == [
        (2.0, 14.0, ("u-0001", "u-0002"))
    ]
    touching = build_windows(
        [utterance("u-0001", 5.0, 6.0), utterance("u-0002", 12.0, 13.0)], frames
    )
    assert len(touching) == 1 and touching[0].end_s == 16.0
    apart = build_windows([utterance("u-0001", 5.0, 6.0), utterance("u-0002", 12.1, 13.0)], frames)
    assert len(apart) == 2


def test_scene_and_motion_frames_that_no_utterance_covers_make_visual_only_windows() -> None:
    frames = frames_of(
        (11.0, "scene", 100.0),
        (30.0, "scene", 100.0),
        (31.5, "motion", 100.0),
        (60.0, "motion", 100.0),
        (45.0, "coarse", 100.0),
        (46.0, "dense", 100.0),
    )
    windows = build_windows([utterance("u-0001", 10.0, 12.0)], frames)
    # 11.0 lies inside the utterance window [7, 15], and coarse/dense frames never start a window.
    assert [(w.start_s, w.end_s, w.kind, w.utterance_ids) for w in windows] == [
        (7.0, 15.0, "speech", ("u-0001",)),
        (27.0, 34.5, "visual_only", ()),
        (57.0, 63.0, "visual_only", ()),
    ]
    assert ids(windows[1]) == ["f-030000", "f-031500"]


def test_a_visual_cluster_next_to_speech_joins_that_window() -> None:
    frames = frames_of((8.0, "coarse", 100.0), (14.0, "motion", 100.0))
    windows = build_windows([utterance("u-0001", 0.0, 4.0)], frames)
    # 14.0 is outside [0, 7]; its window [11, 17] does not touch [0, 7]
    assert [w.kind for w in windows] == ["speech", "visual_only"]
    windows = build_windows([utterance("u-0001", 0.0, 8.0)], frames)
    assert (
        len(windows) == 1
        and windows[0].kind == "speech"
        and ids(windows[0]) == ["f-008000", "f-014000"]
    )


def test_pick_frames_takes_the_sharpest_of_each_time_slot_and_returns_time_order() -> None:
    frames = frames_of(
        *(
            (float(t), "coarse", float(s))
            for t, s in zip(range(12), [5, 9, 1, 2, 8, 3, 4, 7, 6, 2, 3, 9], strict=True)
        )
    )
    got = pick_frames(frames, 0.0, 12.0, 4)  # slots [0,3) [3,6) [6,9) [9,12]
    assert [f.t_s for f in got] == [1.0, 4.0, 7.0, 11.0]


def test_pick_frames_fills_empty_slots_with_the_sharpest_remaining() -> None:
    frames = frames_of(
        (0.0, "coarse", 10.0), (1.0, "coarse", 30.0), (2.0, "coarse", 20.0), (3.0, "coarse", 5.0)
    )
    got = pick_frames(frames, 0.0, 100.0, 3)  # all four fall in the first slot
    assert [f.t_s for f in got] == [0.0, 1.0, 2.0] and {f.sharpness for f in got} == {
        10.0,
        30.0,
        20.0,
    }


def test_pick_frames_keeps_everything_when_it_fits_and_breaks_ties_to_the_earlier_frame() -> None:
    frames = frames_of(1.0, 2.0)
    assert [f.t_s for f in pick_frames(frames, 0.0, 5.0, 8)] == [1.0, 2.0]
    tie = frames_of(
        (1.0, "coarse", 50.0), (2.0, "coarse", 50.0), (7.0, "coarse", 50.0), (8.0, "coarse", 50.0)
    )
    assert [f.t_s for f in pick_frames(tie, 0.0, 10.0, 2)] == [1.0, 7.0]
    assert pick_frames(frames, 0.0, 5.0, 0) == []


def test_a_window_holds_at_most_the_frame_limit() -> None:
    frames = frames_of(*(float(t) for t in range(30)))
    [w] = build_windows([utterance("u-0001", 5.0, 25.0)], frames, max_frames=8)
    assert len(w.frames) == 8 and [f.t_s for f in w.frames] == sorted(f.t_s for f in w.frames)


def test_an_empty_window_is_widened_once_to_six_seconds() -> None:
    frames = frames_of(14.0)
    [w] = build_windows(
        [utterance("u-0001", 20.0, 21.0)], frames
    )  # [17, 24] has nothing; ±6 is [14, 27]
    assert w.widened and ids(w) == ["f-014000"] and (w.start_s, w.end_s) == (14.0, 27.0)
    [none] = build_windows([utterance("u-0001", 20.0, 21.0)], frames_of(5.0))
    assert none.widened and none.frames == ()


def test_a_window_with_frames_is_not_widened() -> None:
    [w] = build_windows([utterance("u-0001", 20.0, 21.0)], frames_of(20.5))
    assert not w.widened and (w.start_s, w.end_s) == (17.0, 24.0)


def test_no_utterances_cuts_the_frames_into_consecutive_visual_windows() -> None:
    frames = frames_of(*(float(t) for t in range(20)))
    windows = build_windows([], frames, max_frames=8)
    assert [(w.id, w.kind, len(w.frames), w.start_s, w.end_s) for w in windows] == [
        ("w-01", "visual_only", 8, 0.0, 7.0),
        ("w-02", "visual_only", 8, 8.0, 15.0),
        ("w-03", "visual_only", 4, 16.0, 19.0),
    ]
    assert build_windows([], []) == []


def test_split_overflow_shows_every_frame_instead_of_sampling() -> None:
    frames = frames_of(*(float(t) for t in range(30)))
    [sampled] = build_windows([utterance("u-0001", 5.0, 25.0)], frames, max_frames=8)
    assert len(sampled.frames) == 8
    split = build_windows(
        [utterance("u-0001", 5.0, 25.0)], frames, max_frames=8, split_overflow=True
    )
    assert [len(w.frames) for w in split] == [
        7,
        7,
        7,
        6,
    ]  # the 27 frames of [2, 28], nearly equal parts
    shown = [f.id for w in split for f in w.frames]
    assert len(shown) == len(set(shown)) == 27
    assert all(
        a.end_s <= b.start_s + 1e-9 or a.end_s == b.start_s
        for a, b in zip(split, split[1:], strict=False)
    )
    assert split[0].start_s == 2.0 and split[-1].end_s == 28.0
    assert all(w.utterance_ids == ("u-0001",) for w in split)


def fixture_inputs() -> tuple[list[dict[str, Any]], list[SourceFrame]]:
    transcript = json.loads((FIXTURES / "transcript.json").read_text(encoding="utf-8"))
    raw = json.loads((FIXTURES / "frames.json").read_text(encoding="utf-8"))
    return transcript["utterances"], parse_frames(raw)


def test_windows_of_the_gajar_ka_halwa_fixture() -> None:
    utterances, frames = fixture_inputs()
    windows = build_windows(utterances, frames)
    assert [(w.id, w.start_s, w.end_s, len(w.frames)) for w in windows] == [
        ("w-01", 0.0, 37.0, 8),
        ("w-02", 37.5, 47.0, 2),
        ("w-03", 52.0, 61.6, 3),
        ("w-04", 68.0, 85.5, 5),
        ("w-05", 89.0, 101.4, 5),
        ("w-06", 107.0, 117.2, 4),
        ("w-07", 125.0, 134.6, 2),
    ]
    # The milk is poured at 71-73 s with nothing said near it: those frames are in a window of their
    # own making.
    pour = windows[3]
    assert {"f-071000", "f-072000", "f-073000"} <= set(ids(pour)) and pour.utterance_ids == (
        "u-0009",
    )
    assert not any(
        a - 3 <= 73.0 and 71.0 <= b + 3 for a, b in ((u["startS"], u["endS"]) for u in utterances)
    )


def test_split_overflow_keeps_the_spoon_frame_of_the_fixture_that_sampling_drops() -> None:
    utterances, frames = fixture_inputs()
    assert "f-018500" not in {f for w in build_windows(utterances, frames) for f in ids(w)}
    split = build_windows(utterances, frames, split_overflow=True)
    holder = next(w for w in split if "f-018500" in ids(w))
    assert "u-0004" in holder.utterance_ids and all(len(w.frames) <= 8 for w in split)


def test_frame_caption_and_frames_parsing() -> None:
    assert frame_caption("f-018500", 18.5) == "Frame f-018500 at 18.500s"
    parsed = parse_frames([frame(5.0), {**frame(2.0), "sharpness": None}])
    assert [f.t_s for f in parsed] == [2.0, 5.0] and parsed[0].sharpness == 0.0
    with pytest.raises(ValueError):
        parse_frames([frame(1.0), frame(1.0)])
    with pytest.raises(KeyError):
        parse_frames([{"id": "f-000001"}])
