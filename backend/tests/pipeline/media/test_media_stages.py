"""The normalize, frames_coarse and frames_dense stages, run on the ffmpeg test double and an
in-memory store."""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from backend.app.pipeline.context import StageCancelled, StageError
from backend.app.pipeline.fakes.ffmpeg import (
    FakeFFmpeg,
    FakeFrame,
    FakeVideo,
    block_image,
    decoded_time,
)
from backend.app.pipeline.fakes.store import MemoryStore
from backend.app.pipeline.keys import (
    audio_key,
    frame_key,
    frames_coarse_key,
    frames_key,
    normalized_key,
    source_key,
    transcript_key,
)
from backend.app.pipeline.lexicon.loader import load_lexicon
from backend.app.pipeline.media.ffmpeg import ToolResult
from backend.app.pipeline.media.frames import (
    Candidate,
    cap_frames,
    extract_coarse_frames,
    extract_dense_frames,
    frame_id,
    mention_windows,
)
from backend.app.pipeline.media.frames import select_frames as select
from backend.app.pipeline.media.motion import MotionUnavailable
from backend.app.pipeline.media.normalize import normalize_job_media
from backend.app.pipeline.schemas.media import CoarseFrames

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
FIXTURES = Path(__file__).resolve().parents[4] / "contracts" / "fixtures" / "gajar_ka_halwa"
LEXICON = load_lexicon()


def no_motion(video: Path) -> list[tuple[float, float]]:
    raise MotionUnavailable("OpenCV is not installed")


def tick() -> float:
    return 100.0


# --- a variable-frame-rate cooking video --------------------------------------------------------

SHOTS = {seed: block_image(seed) for seed in range(1, 9)}
BLURRED = block_image(99, blur=6)


def vfr_times() -> list[float]:
    """0–10 s at 30 fps, 10–20 s at 15 fps with jitter, 20–40 s at 24 fps: no single frame rate
    fits."""
    times = [i / 30 for i in range(300)]
    times += [10 + i / 15 + (0.007 if i % 3 == 1 else 0.0) for i in range(150)]
    times += [20 + i / 24 for i in range(480)]
    return [decoded_time(t) for t in times]


def cooking_video(**kwargs: Any) -> FakeVideo:
    """Shots change every 5 s (scene score 0.6 on the cut); 14–16 s is blurred; 30–35 s holds one
    still image."""
    frames = []
    for t in vfr_times():
        shot = SHOTS[1 + int(t // 5) % 8]
        image = BLURRED if 14 <= t < 16 else shot
        if 30 <= t < 35:
            image = SHOTS[7]
        cut = t > 0 and abs(t / 5 - round(t / 5)) < 1e-9 or t in (10.0, 20.0)
        frames.append(FakeFrame(t, image, scene=0.6 if cut else 0.01))
    return FakeVideo(frames, **kwargs)


@pytest.fixture
def store() -> MemoryStore:
    s = MemoryStore()
    s.put_bytes(source_key(JOB, "video/quicktime"), b"source bytes", "video/quicktime")
    return s


def normalized_store(video: FakeVideo, tmp_path: Path) -> tuple[MemoryStore, FakeFFmpeg]:
    s = MemoryStore()
    s.put_bytes(source_key(JOB, "video/mp4"), b"source bytes", "video/mp4")
    runner = FakeFFmpeg(video)
    normalize_job_media(
        JOB,
        store=s,
        workdir=tmp_path / "n",
        content_type="video/mp4",
        runner=runner,
        min_duration_s=1,
    )
    return s, runner


def tools(calls: Sequence[Sequence[str]]) -> list[str]:
    out = []
    for args in calls:
        name = Path(args[0]).name
        out.append(
            name if name == "ffprobe" else f"ffmpeg>{Path(args[-1]).suffix or Path(args[-1]).name}"
        )
    return out


# --- normalize ---------------------------------------------------------------------------------


def test_normalize_writes_audio_then_video(store: MemoryStore, tmp_path: Path) -> None:
    runner = FakeFFmpeg(cooking_video(width=1920, height=1080, video_codec="hevc"))
    outcome = normalize_job_media(
        JOB,
        store=store,
        workdir=tmp_path,
        content_type="video/quicktime",
        runner=runner,
        clock=tick,
    )
    assert outcome.artifact_keys == [audio_key(JOB), normalized_key(JOB)]
    assert store.writes[-2:] == [audio_key(JOB), normalized_key(JOB)]
    assert store.content_types[audio_key(JOB)] == "audio/flac"
    assert store.content_types[normalized_key(JOB)] == "video/mp4"
    assert tools(runner.calls) == ["ffprobe", "ffmpeg>.mp4", "ffprobe", "ffmpeg>.flac"]
    assert runner.calls[0][-1].endswith("source.mov")
    assert outcome.detail == "Video prepared (0:40, 1280×720)."
    assert outcome.metrics == {
        "duration_s": 39.992,
        "width": 1280.0,
        "height": 720.0,
        "rotation_deg": 0.0,
        "source_fps": 30.0,
        "no_audio": 0.0,
        "latency_s": 0.0,
    }
    assert all(isinstance(v, float) for v in outcome.metrics.values())


def test_normalize_is_idempotent(store: MemoryStore, tmp_path: Path) -> None:
    runner = FakeFFmpeg(cooking_video())
    normalize_job_media(
        JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
    )
    calls = len(runner.calls)
    again = normalize_job_media(
        JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
    )
    assert len(runner.calls) == calls
    assert again.artifact_keys == [audio_key(JOB), normalized_key(JOB)]
    assert again.metrics == {"reused": 1.0, "no_audio": 0.0}


def test_no_audio_track_sets_the_flag_and_skips_flac(store: MemoryStore, tmp_path: Path) -> None:
    runner = FakeFFmpeg(cooking_video(audio_codec=None))
    outcome = normalize_job_media(
        JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
    )
    assert outcome.metrics["no_audio"] == 1.0
    assert outcome.artifact_keys == [normalized_key(JOB)] and not store.exists(audio_key(JOB))
    assert tools(runner.calls) == ["ffprobe", "ffmpeg>.mp4", "ffprobe"]
    assert "-c:a" not in runner.calls[1]
    assert outcome.detail.endswith("It has no sound, so the recipe will come from what is shown.")
    again = normalize_job_media(
        JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
    )
    assert again.metrics == {"reused": 1.0, "no_audio": 1.0} and again.artifact_keys == [
        normalized_key(JOB)
    ]


def test_portrait_phone_video_is_rotated_and_scaled(store: MemoryStore, tmp_path: Path) -> None:
    runner = FakeFFmpeg(cooking_video(width=1920, height=1080, rotation=-90, video_codec="hevc"))
    outcome = normalize_job_media(
        JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
    )
    assert (
        outcome.metrics["width"],
        outcome.metrics["height"],
        outcome.metrics["rotation_deg"],
    ) == (720, 1280, -90)


@pytest.mark.parametrize(
    ("video", "code"),
    [
        ({"video_codec": "prores"}, "unsupported_codec"),
        ({"container": "matroska,webm"}, "invalid_media"),
        ({"duration_s": 12.0}, "media_too_short"),
        ({"duration_s": 301.0}, "media_too_long"),
    ],
)
def test_files_outside_the_allow_list_fail_before_ffmpeg(
    store: MemoryStore, tmp_path: Path, video: dict[str, Any], code: str
) -> None:
    runner = FakeFFmpeg(cooking_video(**video))
    with pytest.raises(StageError) as info:
        normalize_job_media(
            JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
        )
    assert (info.value.code, info.value.retryable) == (code, False)
    assert tools(runner.calls) == ["ffprobe"] and not store.exists(normalized_key(JOB))


def test_unknown_content_type_is_invalid_media(store: MemoryStore, tmp_path: Path) -> None:
    with pytest.raises(StageError) as info:
        normalize_job_media(
            JOB,
            store=store,
            workdir=tmp_path,
            content_type="text/plain",
            runner=FakeFFmpeg(cooking_video()),
        )
    assert info.value.code == "invalid_media"


def failing_at(
    step: str, result: ToolResult | None = None, *, timed_out: bool = False, missing: bool = False
) -> Any:
    """A ``fail`` hook for FakeFFmpeg: break the command whose kind is ``step``."""
    from backend.app.pipeline.media.ffmpeg import ToolError

    def hook(args: Sequence[str]) -> ToolResult | None:
        name = Path(args[0]).name
        target = Path(args[-1]).name
        kind = {"ffprobe": f"probe:{target}"}.get(name, f"ffmpeg:{Path(target).suffix}")
        if kind != step:
            return None
        if timed_out:
            raise ToolError(name, "timed out after 600 s", timed_out=True)
        if missing:
            raise ToolError(name, "not installed")
        return result or ToolResult(1, "", f"{args[-1]}: Invalid data found when processing input")

    return hook


@pytest.mark.parametrize(
    ("step", "kwargs", "code", "retryable"),
    [
        ("probe:source.mov", {}, "invalid_media", False),
        ("probe:source.mov", {"result": ToolResult(0, "not json", "")}, "invalid_media", False),
        ("ffmpeg:.mp4", {}, "invalid_media", False),
        ("ffmpeg:.mp4", {"timed_out": True}, "processing_failed", True),
        ("ffmpeg:.mp4", {"missing": True}, "processing_failed", False),
        ("probe:normalized.mp4", {}, "processing_failed", True),
        (
            "probe:normalized.mp4",
            {
                "result": ToolResult(
                    0,
                    json.dumps(
                        FakeVideo(
                            [FakeFrame(0, SHOTS[1])], video_codec="hevc", duration_s=40
                        ).probe_json()
                    ),
                    "",
                )
            },
            "processing_failed",
            True,
        ),
        ("ffmpeg:.flac", {}, "processing_failed", True),
    ],
)
def test_tool_failures_map_to_contract_errors(
    store: MemoryStore,
    tmp_path: Path,
    step: str,
    kwargs: dict[str, Any],
    code: str,
    retryable: bool,
) -> None:
    runner = FakeFFmpeg(cooking_video(), fail=failing_at(step, **kwargs))
    with pytest.raises(StageError) as info:
        normalize_job_media(
            JOB, store=store, workdir=tmp_path, content_type="video/quicktime", runner=runner
        )
    assert (info.value.code, info.value.retryable) == (code, retryable)
    assert str(tmp_path) not in info.value.message and str(tmp_path) not in (
        info.value.log_detail or ""
    )
    assert not store.exists(normalized_key(JOB))


def test_normalize_stops_when_cancelled(store: MemoryStore, tmp_path: Path) -> None:
    runner = FakeFFmpeg(cooking_video())
    with pytest.raises(StageCancelled):
        normalize_job_media(
            JOB,
            store=store,
            workdir=tmp_path,
            content_type="video/quicktime",
            runner=runner,
            cancelled=lambda: True,
        )
    assert tools(runner.calls) == ["ffprobe"]


# --- selection rules
# ---------------------------------------------------------------------------------


def cand(
    t: float, sampling: Any = "coarse", sharpness: float = 100.0, phash: int | None = None
) -> Candidate:
    """A candidate; without ``phash`` it gets a random one, so it is no near-duplicate of
    anything."""
    bits = random.Random(t).getrandbits(64) if phash is None else phash  # noqa: S311 - seeded test data, not security
    return Candidate(frame_id(t), t, sampling, sharpness, bits, 768, 432, None)


def test_frame_ids_are_milliseconds_of_the_pts() -> None:
    assert [frame_id(t) for t in (0.0, 18.5, 0.0333333, 2.0336, 123.4567)] == [
        "f-000000",
        "f-018500",
        "f-000033",
        "f-002034",
        "f-123457",
    ]


def test_collision_first_wins_then_blur_then_duplicates_keep_the_sharper() -> None:
    far = 0xFFFF_FFFF_0000_0000
    sel = select(
        [
            cand(1.0, "coarse", 100),
            cand(1.0, "scene", 500),  # same ID: the coarse frame (first) wins
            cand(2.0, "coarse", 59.9),  # blurry
            cand(3.0, "coarse", 80, phash=0b111),
            cand(3.5, "scene", 90, phash=0b1),  # 2 bits apart: keep 3.5
            cand(5.0, "coarse", 80, phash=0),
            cand(6.1, "scene", 90, phash=0),  # >1 s apart: both kept
            cand(8.0, "coarse", 80, phash=0),
            cand(8.5, "motion", 70, phash=far),  # far apart in hash: both
        ]
    )
    assert [(c.t_s, c.sampling) for c in sel.kept] == [
        (1.0, "coarse"),
        (3.5, "scene"),
        (5.0, "coarse"),
        (6.1, "scene"),
        (8.0, "coarse"),
        (8.5, "motion"),
    ]
    assert dict(sel.dropped) == {"collision": 1, "blurry": 1, "duplicate": 1}


def test_near_duplicate_boundary_is_six_bits_within_one_second() -> None:
    six, seven = 0b111111, 0b1111111
    assert (
        len(select([cand(1.0, sharpness=100, phash=0), cand(2.0, sharpness=90, phash=six)]).kept)
        == 1
    )
    assert (
        len(select([cand(1.0, sharpness=100, phash=0), cand(2.0, sharpness=90, phash=seven)]).kept)
        == 2
    )
    assert (
        len(select([cand(1.0, sharpness=100, phash=0), cand(2.001, sharpness=90, phash=six)]).kept)
        == 2
    )


def test_cap_keeps_dense_then_motion_then_scene_then_coarse_spread_over_time() -> None:
    frames = (
        [cand(t, "coarse") for t in range(0, 40, 2)]
        + [cand(t + 0.3, "scene") for t in range(0, 40, 5)]
        + [cand(t + 0.6, "motion") for t in (3, 9)]
        + [cand(t + 0.9, "dense") for t in range(10, 14)]
    )
    kept = cap_frames(frames, 10)
    assert sorted(c.sampling for c in kept).count("dense") == 4
    assert sorted(c.sampling for c in kept).count("motion") == 2
    scene = [c.t_s for c in kept if c.sampling == "scene"]
    assert scene == [0.3, 10.3, 25.3, 35.3]  # 4 of 8, evenly spread, both ends kept
    assert [c.t_s for c in kept] == sorted(c.t_s for c in kept)
    assert len(cap_frames(frames, 3)) == 3 and {c.sampling for c in cap_frames(frames, 3)} == {
        "dense"
    }
    assert [c.t_s for c in cap_frames(frames, 1)] == [12.9]  # one of four: the middle one
    sel = select(frames, cap=10)
    assert len(sel.kept) == 10 and sel.dropped["cap"] == len(frames) - 10


# --- frames_coarse
# ---------------------------------------------------------------------------------


def coarse_run(
    tmp_path: Path, video: FakeVideo | None = None, motion: Any = no_motion, **kwargs: Any
) -> tuple[MemoryStore, FakeFFmpeg, Any]:
    store, runner = normalized_store(video or cooking_video(), tmp_path)
    outcome = extract_coarse_frames(
        JOB,
        store=store,
        workdir=tmp_path / "c",
        runner=runner,
        motion_sampler=motion,
        clock=tick,
        **kwargs,
    )
    return store, runner, outcome


def every_two_seconds(times: list[float]) -> list[float]:
    """What ``select='isnan(prev_selected_t)+gte(t-prev_selected_t,2)'`` picks, written out."""
    picked: list[float] = []
    for t in times:
        if not picked or t - picked[-1] >= 2:
            picked.append(t)
    return picked


def test_coarse_frames_carry_the_true_pts_of_a_vfr_video(tmp_path: Path) -> None:
    video = cooking_video()
    for i, frame in enumerate(video.frames):  # nudge some frames off the 2-s grid
        frame.t = decoded_time(frame.t + (0.013 if i % 5 == 2 else 0.0))
    store, _, outcome = coarse_run(tmp_path, video)
    frames = CoarseFrames.model_validate(store.get_json(frames_coarse_key(JOB))).frames
    times = {f.t for f in video.frames}
    coarse = [f.t_s for f in frames if f.sampling == "coarse"]
    assert all(f.t_s in times for f in frames)  # every time is a real frame's PTS
    assert all(f.id == frame_id(f.t_s) for f in frames)
    expected = every_two_seconds([f.t for f in video.frames])
    assert outcome.metrics["candidates_coarse"] == len(expected) == 20
    assert set(coarse) <= set(expected) and len(coarse) >= 12
    assert any(t != round(t) for t in expected)  # picked as they come, off the grid
    assert not any(14 <= f.t_s < 16 for f in frames)  # the blurred part is gone
    assert len([f for f in frames if 30 <= f.t_s < 35]) <= 3  # the still part: no 1-s duplicates
    assert outcome.metrics["dropped_blurry"] >= 1 and outcome.metrics["motion_unavailable"] == 1.0
    assert outcome.detail == f"{len(frames)} frames picked from the video."


def test_scene_cuts_are_candidates_and_collide_with_coarse_frames(tmp_path: Path) -> None:
    _, _, outcome = coarse_run(tmp_path)
    assert outcome.metrics["candidates_scene"] == 7  # cuts at 5, 10, … 35 s
    assert outcome.metrics["dropped_collision"] >= 3  # 10, 20, 30 s are coarse frames too


def test_coarse_sampling_takes_one_frame_every_two_seconds_and_nothing_else(
    tmp_path: Path,
) -> None:
    """SAMPLING=coarse, the baseline that event sampling is compared with."""
    s, runner = normalized_store(cooking_video(), tmp_path)

    def sampler(path: Path) -> list[tuple[float, float]]:
        raise AssertionError("motion is not measured")

    done = extract_coarse_frames(
        JOB, store=s, workdir=tmp_path, runner=runner, motion_sampler=sampler, events=False
    )
    record = CoarseFrames.model_validate(s.get_json(frames_coarse_key(JOB)))
    assert record.frames and {f.sampling for f in record.frames} == {"coarse"}
    assert done.metrics["candidates_scene"] == done.metrics["candidates_motion"] == 0.0
    s.put_json(
        transcript_key(JOB), {"utterances": [utterance("u-0001", 11.0, 13.0, "थोड़ा सा घी डाल दो")]}
    )
    before = len(runner.calls)
    extract_dense_frames(JOB, store=s, workdir=tmp_path, runner=runner, events=False)
    assert {f["sampling"] for f in s.get_json(frames_key(JOB))} == {"coarse"}
    assert len(runner.calls) == before


def test_coarse_uploads_jpegs_then_writes_the_json_last(tmp_path: Path) -> None:
    store, _, outcome = coarse_run(tmp_path)
    data = store.get_json(frames_coarse_key(JOB))
    assert set(data) == {"jobId", "durationS", "frames"} and data["durationS"] == pytest.approx(
        39.99, abs=0.01
    )
    first = data["frames"][0]
    assert set(first) == {"id", "tS", "s3Key", "width", "height", "sampling", "sharpness", "phash"}
    assert first["s3Key"] == frame_key(JOB, first["id"]) and (first["width"], first["height"]) == (
        768,
        432,
    )
    assert store.writes[-1] == frames_coarse_key(JOB)
    assert outcome.artifact_keys[-1] == frames_coarse_key(JOB)
    for f in data["frames"]:
        assert store.content_types[f["s3Key"]] == "image/jpeg"
    assert len(store.keys(f"jobs/{JOB}/frames/")) == len(data["frames"])


def test_coarse_is_idempotent(tmp_path: Path) -> None:
    store, runner, first = coarse_run(tmp_path)
    calls = len(runner.calls)
    again = extract_coarse_frames(
        JOB, store=store, workdir=tmp_path / "c", runner=runner, motion_sampler=no_motion
    )
    assert len(runner.calls) == calls and again.metrics == {
        "reused": 1.0,
        "frames": first.metrics["frames"],
    }


def test_motion_peaks_are_extracted_at_the_exact_frame(tmp_path: Path) -> None:
    video = cooking_video(video_start_s=0.5)  # OpenCV counts from the video stream's start
    peak = decoded_time(10 + 31 / 15 + 0.007)  # a jittered 15 fps frame: 12.073698
    for frame in video.frames:  # something happens at the peaks: new images
        if frame.t in (peak, 37.0):
            frame.image = block_image(500 + round(frame.t))

    def sampler(path: Path) -> list[tuple[float, float]]:
        samples = [(round(t - 0.5, 6), 1.0) for t in vfr_times()[::8] if t >= 0.5]
        samples.append((round(peak - 0.5, 6), 20.0))
        samples.append(
            (round(37.0 - 0.5, 6), 18.0)
        )  # no frame at 37.000 in the 24 fps part: 37.0 is one
        samples.append((round(38.01 - 0.5, 6), 18.0))  # no frame within 4 ms of 38.01
        return sorted(samples)

    store, _, outcome = coarse_run(tmp_path, video, motion=sampler)
    frames = CoarseFrames.model_validate(store.get_json(frames_coarse_key(JOB))).frames
    motion = sorted(f.t_s for f in frames if f.sampling == "motion")
    assert motion == [round(peak, 6), 37.0]
    assert outcome.metrics["motion_peaks"] == 3 and outcome.metrics["motion_unmatched"] == 1
    assert outcome.metrics["motion_unavailable"] == 0.0


def test_coarse_needs_the_normalized_video(tmp_path: Path) -> None:
    with pytest.raises(StageError) as info:
        extract_coarse_frames(
            JOB, store=MemoryStore(), workdir=tmp_path, runner=FakeFFmpeg(cooking_video())
        )
    assert (info.value.code, info.value.retryable) == ("processing_failed", True)


def test_coarse_extraction_failure_is_retryable(tmp_path: Path) -> None:
    store, runner = normalized_store(cooking_video(), tmp_path)
    runner.fail = failing_at("ffmpeg:.jpg")
    with pytest.raises(StageError) as info:
        extract_coarse_frames(
            JOB, store=store, workdir=tmp_path / "c", runner=runner, motion_sampler=no_motion
        )
    assert (info.value.code, info.value.retryable) == ("processing_failed", True)
    assert not store.exists(frames_coarse_key(JOB))


def test_a_video_that_decodes_to_nothing_fails_instead_of_giving_no_frames(tmp_path: Path) -> None:
    with pytest.raises(StageError) as info:
        coarse_run(tmp_path, FakeVideo([], duration_s=60.0))
    assert (info.value.code, info.value.retryable) == ("processing_failed", True)
    assert info.value.log_detail == "normalized.mp4 gave no frames"


def test_coarse_stops_when_cancelled(tmp_path: Path) -> None:
    store, runner = normalized_store(cooking_video(), tmp_path)
    with pytest.raises(StageCancelled):
        extract_coarse_frames(
            JOB,
            store=store,
            workdir=tmp_path / "c",
            runner=runner,
            motion_sampler=no_motion,
            cancelled=lambda: True,
        )


def test_showinfo_and_file_count_mismatch_is_an_error(tmp_path: Path) -> None:
    store, runner = normalized_store(cooking_video(), tmp_path)
    real = runner._extract

    def one_missing(video: FakeVideo, graph: str, pattern: str) -> ToolResult:
        out = real(video, graph, pattern)
        Path(pattern.replace("%05d", "00001")).unlink()
        return out

    runner._extract = one_missing  # type: ignore[method-assign]
    with pytest.raises(StageError) as info:
        extract_coarse_frames(
            JOB, store=store, workdir=tmp_path / "c", runner=runner, motion_sampler=no_motion
        )
    assert "timestamps logged" in (info.value.log_detail or "")


# --- frames_dense ---------------------------------------------------------------------------------


def utterance(uid: str, start: float, end: float, text: str) -> dict[str, Any]:
    return {
        "id": uid,
        "startS": start,
        "endS": end,
        "textOriginal": text,
        "textCorrected": None,
        "translationEn": None,
        "languageCodes": ["hi-IN"],
        "confidence": 0.9,
        "lowConfidenceSpans": [],
    }


TRANSCRIPT = {
    "jobId": JOB,
    "source": "amazon-transcribe",
    "utterances": [
        utterance("u-0001", 1.0, 2.5, "आज हम हलवा बनाएंगे।"),
        utterance("u-0002", 21.0, 23.0, "अब 500 gram गाजर डालो।"),
        utterance("u-0003", 25.0, 26.0, "इसमें चीनी मिलाओ।"),
        utterance("u-0004", 30.0, 31.0, "अच्छे से चलाते रहो।"),
        utterance("u-0005", 37.0, 39.5, "थोड़ा सा घी डालो।"),
    ],
}


def test_mention_windows_come_from_the_lexicon_and_numerals() -> None:
    windows = mention_windows(TRANSCRIPT["utterances"], LEXICON, 39.99)  # type: ignore[arg-type]
    assert windows == [(18.0, 29.0), (34.0, 39.99)]  # u2+u3 merged; u5 clipped at the end
    fixture = json.loads((FIXTURES / "transcript.json").read_text(encoding="utf-8"))
    assert mention_windows(fixture["utterances"], LEXICON, 1000.0)


def dense_run(
    tmp_path: Path, transcript: Any = TRANSCRIPT, **kwargs: Any
) -> tuple[MemoryStore, FakeFFmpeg, Any]:
    store, runner, _ = coarse_run(tmp_path)
    store.put_json(transcript_key(JOB), transcript)
    outcome = extract_dense_frames(
        JOB,
        store=store,
        workdir=tmp_path / "d",
        lexicon=LEXICON,
        runner=runner,
        clock=tick,
        **kwargs,
    )
    return store, runner, outcome


def test_dense_frames_fill_the_mention_windows(tmp_path: Path) -> None:
    store, _, outcome = dense_run(tmp_path)
    frames = store.get_json(frames_key(JOB))
    dense = [f for f in frames if f["sampling"] == "dense"]
    assert dense and all(18.0 <= f["tS"] <= 29.0 or 34.0 <= f["tS"] <= 39.99 for f in dense)
    assert not [
        f for f in dense if 34.0 <= f["tS"] < 35.0 and f["tS"] > 34.0
    ]  # still image: duplicates
    gaps = [b["tS"] - a["tS"] for a, b in zip(dense, dense[1:], strict=False) if b["tS"] < 29.0]
    assert gaps and min(gaps) >= 0.5 - 1e-9
    assert [f["tS"] for f in frames] == sorted(f["tS"] for f in frames)
    assert set(frames[0]) == set(
        json.loads((FIXTURES / "frames.json").read_text(encoding="utf-8"))[0]
    )
    assert outcome.metrics["windows"] == 2.0 and outcome.metrics["window_s"] == pytest.approx(
        16.992
    )
    assert outcome.metrics["frames"] == len(frames) and outcome.metrics["frames_dense"] == len(
        dense
    )
    assert store.writes[-1] == frames_key(JOB)
    for f in dense:
        assert store.content_types[f["s3Key"]] == "image/jpeg"


def test_dense_cap_keeps_window_frames_first(tmp_path: Path) -> None:
    full, _, _ = dense_run(tmp_path / "full")
    uncapped = full.get_json(frames_key(JOB))
    by_kind = {
        k: [f["id"] for f in uncapped if f["sampling"] == k]
        for k in ("dense", "motion", "scene", "coarse")
    }
    cap = len(by_kind["dense"]) + 2  # all dense frames and two scene frames fit, no coarse one
    assert len(by_kind["scene"]) > 2 and len(uncapped) > cap
    store, _, outcome = dense_run(tmp_path / "capped", max_frames_total=cap)
    frames = store.get_json(frames_key(JOB))
    assert len(frames) == cap and outcome.metrics["dropped_cap"] == len(uncapped) - cap
    assert [f["id"] for f in frames if f["sampling"] == "dense"] == by_kind["dense"]
    scene = [f["id"] for f in frames if f["sampling"] == "scene"]
    assert scene == [by_kind["scene"][0], by_kind["scene"][-1]]
    assert not [f for f in frames if f["sampling"] == "coarse"]
    assert (
        outcome.detail == f"{cap} frames ready for analysis (the most useful of {len(uncapped)})."
    )


def test_dense_without_mentions_keeps_coarse_frames_and_skips_ffmpeg(tmp_path: Path) -> None:
    quiet = {**TRANSCRIPT, "utterances": [TRANSCRIPT["utterances"][0], TRANSCRIPT["utterances"][3]]}  # type: ignore
    store, runner, _ = coarse_run(tmp_path)
    coarse = store.get_json(frames_coarse_key(JOB))["frames"]
    store.put_json(transcript_key(JOB), quiet)
    calls = len(runner.calls)
    outcome = extract_dense_frames(
        JOB, store=store, workdir=tmp_path / "d", lexicon=LEXICON, runner=runner
    )
    assert len(runner.calls) == calls and outcome.metrics["windows"] == 0.0
    assert [f["id"] for f in store.get_json(frames_key(JOB))] == [f["id"] for f in coarse]
    assert outcome.artifact_keys == [frames_key(JOB)]


def test_dense_with_an_empty_transcript_from_a_silent_video(tmp_path: Path) -> None:
    store, _, outcome = dense_run(
        tmp_path, transcript={"jobId": JOB, "utterances": [], "source": "amazon-transcribe"}
    )
    assert outcome.metrics["windows"] == 0.0 and store.exists(frames_key(JOB))


def test_dense_is_idempotent(tmp_path: Path) -> None:
    store, runner, first = dense_run(tmp_path)
    calls = len(runner.calls)
    again = extract_dense_frames(
        JOB, store=store, workdir=tmp_path / "d", lexicon=LEXICON, runner=runner
    )
    assert len(runner.calls) == calls and again.metrics == {
        "reused": 1.0,
        "frames": first.metrics["frames"],
    }


@pytest.mark.parametrize(
    "transcript",
    [
        None,
        {"utterances": "x"},
        {"utterances": [{"startS": 1}]},
        {"utterances": [utterance("u-0001", 5.0, 4.0, "गाजर")]},
        {"utterances": [{**utterance("u", 1, 2, "x"), "textOriginal": None}]},
    ],
)
def test_dense_rejects_a_missing_or_malformed_transcript(tmp_path: Path, transcript: Any) -> None:
    store, runner, _ = coarse_run(tmp_path)
    if transcript is not None:
        store.put_json(transcript_key(JOB), transcript)
    with pytest.raises(StageError) as info:
        extract_dense_frames(
            JOB, store=store, workdir=tmp_path / "d", lexicon=LEXICON, runner=runner
        )
    assert (info.value.code, info.value.retryable) == ("processing_failed", True)


def test_dense_needs_frames_coarse_and_a_valid_cap(tmp_path: Path) -> None:
    store = MemoryStore()
    with pytest.raises(StageError):
        extract_dense_frames(JOB, store=store, workdir=tmp_path, lexicon=LEXICON)
    store.put_json(frames_coarse_key(JOB), {"jobId": JOB, "frames": "nope"})
    with pytest.raises(StageError):
        extract_dense_frames(JOB, store=store, workdir=tmp_path, lexicon=LEXICON)
    with pytest.raises(ValueError):
        extract_dense_frames(
            JOB, store=store, workdir=tmp_path, lexicon=LEXICON, max_frames_total=0
        )


def test_written_jpegs_are_768_on_the_long_edge(tmp_path: Path) -> None:
    portrait = FakeVideo(
        [FakeFrame(i / 10, block_image(i)) for i in range(0, 400, 7)], width=720, height=1280
    )
    for f in portrait.frames:
        f.image = f.image.resize((720, 1280))
    store, _, _ = coarse_run(tmp_path, portrait)
    first = store.get_json(frames_coarse_key(JOB))["frames"][0]
    assert (first["width"], first["height"]) == (432, 768)
    path = tmp_path / "check.jpg"
    path.write_bytes(store.objects[first["s3Key"]])
    with Image.open(path) as img:
        assert img.size == (432, 768)
