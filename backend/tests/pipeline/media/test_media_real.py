"""The media stages against real ffmpeg/ffprobe and real OpenCV (handoffs/HANDOFF_MEMBER_3_AI.md,
M3.3 tests).

Every clip is synthetic, generated at test time and never committed (docs/TESTING.md §6). The module
is skipped when
``ffmpeg``/``ffprobe`` are not on PATH.

Clips whose frames must survive the blur filter are at least 640 px wide: a 320 px clip scores about
60 (the threshold) once scaled up to 768 px, while 640 px and wider score 130 or more and a truly
blurred one scores under 2.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from backend.app.pipeline.context import StageError
from backend.app.pipeline.fakes.ffmpeg import block_image
from backend.app.pipeline.fakes.store import MemoryStore
from backend.app.pipeline.keys import (
    audio_key,
    frames_coarse_key,
    frames_key,
    normalized_key,
    source_key,
    transcript_key,
)
from backend.app.pipeline.lexicon.loader import load_lexicon
from backend.app.pipeline.media.ffmpeg import extract_frames, scene_select, subprocess_runner
from backend.app.pipeline.media.frames import extract_coarse_frames, extract_dense_frames
from backend.app.pipeline.media.motion import sample_motion
from backend.app.pipeline.media.normalize import normalize_job_media
from backend.app.pipeline.media.probe import probe
from backend.app.pipeline.schemas.media import CoarseFrames

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
LEXICON = load_lexicon()
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]


def run_ffmpeg(args: list[str]) -> None:
    done = subprocess.run(  # noqa: S603 - argument list, no shell
        ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *args],  # noqa: S607 - found on PATH
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def clip(
    path: Path,
    *,
    size: str = "640x360",
    rate: int = 24,
    duration: float = 2.0,
    audio: bool = False,
    vf: str | None = None,
) -> None:
    """A moving, detailed test pattern (``testsrc2``), optionally filtered and with a sine tone."""
    args = ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration={duration}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-c:a", "aac"]
    if vf:
        args += ["-vf", vf]
    run_ffmpeg([*args, *X264, str(path)])


# A phone-like variable frame rate: 30 fps with each frame up to 24 ms late (so some are 9 ms
# apart), slowing to
# about 19 fps from frame 45 on.
JITTER = "N/30+0.012*mod(N,3)+gte(N,45)*(N-45)*0.02"


def jitter_times(n: int) -> list[float]:
    return [i / 30 + 0.012 * (i % 3) + (max(0, i - 45) * 0.02) for i in range(n)]


def vfr_clip(path: Path, *, duration: float = 3.0) -> list[float]:
    """Writes the clip and returns the time of each frame in it."""
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=640x360:rate=30:duration={duration}",
            "-vf",
            f"settb=1/90000,setpts='({JITTER})/TB'",
            "-fps_mode",
            "passthrough",
            "-enc_time_base",
            "1:90000",
            *X264,
            "-video_track_timescale",
            "90000",
            str(path),
        ]
    )
    return jitter_times(round(30 * duration))


def stills_clip(path: Path, tmp_path: Path, stills: list[tuple[int, float]]) -> None:
    """Hard cuts between still pictures: ``(seed, seconds)`` each."""
    inputs: list[str] = []
    for i, (seed, seconds) in enumerate(stills):
        picture = tmp_path / f"still{i}.png"
        block_image(seed).save(picture, "PNG")
        inputs += ["-loop", "1", "-framerate", "24", "-t", str(seconds), "-i", str(picture)]
    run_ffmpeg([*inputs, "-filter_complex", f"concat=n={len(stills)}:v=1:a=0", *X264, str(path)])


def ffprobe_times(video: Path) -> list[float]:
    """Every frame's presentation time according to ffprobe, independently of the code under
    test."""
    done = subprocess.run(  # noqa: S603 - argument list, no shell
        [  # noqa: S607 - found on PATH
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "frame=pts_time",
            "-of",
            "json",
            str(video),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return [float(f["pts_time"]) for f in json.loads(done.stdout)["frames"]]


def location_tags(path: Path) -> list[str]:
    done = subprocess.run(  # noqa: S603 - argument list, no shell
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],  # noqa: S607 - found on PATH
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    data = json.loads(done.stdout)
    return [
        v
        for part in [data["format"], *data["streams"]]
        for k, v in (part.get("tags") or {}).items()
        if "location" in k.lower()
    ]


def assert_plays(path: Path) -> None:
    # The fine clock is for the check itself: on the default one, close frames are reported as a
    # timestamp error.
    done = subprocess.run(  # noqa: S603 - argument list, no shell
        ["ffmpeg", "-v", "error", "-i", str(path), "-enc_time_base", "1:90000", "-f", "null", "-"],  # noqa: S607 - found on PATH
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0 and not done.stderr.strip(), done.stderr


def normalized(source: Path, tmp_path: Path) -> tuple[MemoryStore, Any, Path]:
    """Run the normalize stage on ``source``; returns the store, the outcome and a local copy of
    normalized.mp4."""
    store = MemoryStore()
    store.put_bytes(source_key(JOB, "video/mp4"), source.read_bytes(), "video/mp4")
    outcome = normalize_job_media(
        JOB, store=store, workdir=tmp_path / "norm", content_type="video/mp4", min_duration_s=1.0
    )
    out = tmp_path / "normalized.mp4"
    out.write_bytes(store.objects[normalized_key(JOB)])
    return store, outcome, out


def coarse(
    store: MemoryStore, tmp_path: Path, **kwargs: Any
) -> tuple[CoarseFrames, dict[str, float]]:
    outcome = extract_coarse_frames(JOB, store=store, workdir=tmp_path / "coarse", **kwargs)
    return CoarseFrames.model_validate(store.get_json(frames_coarse_key(JOB))), outcome.metrics


def no_motion(video: Path) -> list[tuple[float, float]]:
    return []


# --- normalize --------------------------------------------------------------------------------


def test_the_normalized_file_plays_with_h264_and_aac(tmp_path: Path) -> None:
    clip(tmp_path / "source.mp4", audio=True)
    store, outcome, out = normalized(tmp_path / "source.mp4", tmp_path)
    assert_plays(out)
    info = probe(out, subprocess_runner)
    assert info.video is not None and info.video.codec == "h264"
    assert info.audio is not None and info.audio.codec == "aac"
    assert outcome.metrics["no_audio"] == 0.0
    flac = tmp_path / "audio.flac"
    flac.write_bytes(store.objects[audio_key(JOB)])
    sound = subprocess.run(  # noqa: S603 - argument list, no shell
        [  # noqa: S607 - found on PATH
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,sample_rate,channels",
            "-of",
            "csv=p=0",
            str(flac),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert sound.stdout.strip() == "flac,16000,1"


def test_a_silent_clip_sets_the_no_audio_flag(tmp_path: Path) -> None:
    clip(tmp_path / "source.mp4")
    store, outcome, out = normalized(tmp_path / "source.mp4", tmp_path)
    assert outcome.metrics["no_audio"] == 1.0 and not store.exists(audio_key(JOB))
    assert_plays(out)
    assert probe(out, subprocess_runner).audio is None


def test_normalize_keeps_every_frame_of_a_vfr_clip_at_its_own_time(tmp_path: Path) -> None:
    """With ffmpeg's default encoder clock this clip loses 9 of its 90 frames and moves others by up
    to 20 ms."""
    want = vfr_clip(tmp_path / "source.mp4")
    assert ffprobe_times(tmp_path / "source.mp4") == pytest.approx(want, abs=1e-4)
    _, _, out = normalized(tmp_path / "source.mp4", tmp_path)
    assert_plays(out)
    assert ffprobe_times(out) == pytest.approx(want, abs=1e-4)


def test_an_unsupported_codec_is_refused(tmp_path: Path) -> None:
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240:rate=25:duration=1.5",
            "-c:v",
            "mpeg2video",
            str(tmp_path / "source.mp4"),
        ]
    )
    with pytest.raises(StageError) as info:
        normalized(tmp_path / "source.mp4", tmp_path)
    assert info.value.code == "unsupported_codec"


def test_a_large_clip_is_scaled_to_1280(tmp_path: Path) -> None:
    clip(tmp_path / "source.mp4", size="1080x1920", duration=1.5)
    _, outcome, out = normalized(tmp_path / "source.mp4", tmp_path)
    assert (outcome.metrics["width"], outcome.metrics["height"]) == (720.0, 1280.0)
    assert_plays(out)


def test_a_phone_rotation_flag_is_applied_and_location_is_stripped(tmp_path: Path) -> None:
    """A phone stores a portrait video sideways with a rotation flag, and often a GPS position."""
    upright = tmp_path / "flat.mp4"
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=320x360:r=24:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x360:r=24:d=1.5",
            "-filter_complex",
            "hstack",
            *X264,
            str(upright),
        ]
    )
    source = tmp_path / "source.mp4"
    run_ffmpeg(
        [
            "-display_rotation:v:0",
            "90",
            "-i",
            str(upright),
            "-c",
            "copy",
            "-metadata",
            "location=+25.5941+085.1376/",
            str(source),
        ]
    )
    before = probe(source, subprocess_runner)
    assert (
        before.video is not None
        and abs(before.video.rotation) == 90
        and before.display_size == (360, 640)
    )
    assert any(v.startswith("+25.59") for v in location_tags(source))

    _, outcome, out = normalized(source, tmp_path)
    after = probe(out, subprocess_runner)
    assert after.video is not None and (
        after.video.width,
        after.video.height,
        after.video.rotation,
    ) == (360, 640, 0)
    assert abs(outcome.metrics["rotation_deg"]) == 90.0
    assert location_tags(out) == []
    # The picture itself turned: left/right halves became bottom/top (90° counter-clockwise).
    frame = extract_frames(out, "1", tmp_path / "look", "a", subprocess_runner)[0]
    pixels = np.asarray(Image.open(frame.path).convert("RGB"), dtype=float)
    top, bottom = pixels[:300].mean(axis=(0, 1)), pixels[-300:].mean(axis=(0, 1))
    assert top[2] > top[0] + 100 and bottom[0] > bottom[2] + 100


# --- frame extraction -------------------------------------------------------------------------


def test_every_closely_spaced_frame_is_extracted_with_its_own_time(tmp_path: Path) -> None:
    """Ten tries, because with the default encoder clock this failed only about half the time."""
    want = vfr_clip(tmp_path / "clip.mp4")
    for _ in range(10):
        found = extract_frames(tmp_path / "clip.mp4", "1", tmp_path / "out", "a", subprocess_runner)
        assert [f.t_s for f in found] == pytest.approx(want, abs=1e-4)
        assert all(f.path.stat().st_size > 0 for f in found)


def test_a_pass_that_matches_no_frame_gives_no_frames(tmp_path: Path) -> None:
    """ffmpeg exits with an error when ``select`` passes nothing, such as a video with no scene
    cut."""
    stills_clip(tmp_path / "clip.mp4", tmp_path, [(1, 2.0)])
    assert (
        extract_frames(
            tmp_path / "clip.mp4", scene_select(0.3), tmp_path / "out", "s", subprocess_runner
        )
        == []
    )


# --- frames_coarse ----------------------------------------------------------------------------


def test_coarse_frame_ids_are_the_decoded_times_of_a_vfr_clip(tmp_path: Path) -> None:
    vfr_clip(tmp_path / "source.mp4", duration=6.0)
    store, _, out = normalized(tmp_path / "source.mp4", tmp_path)
    result, metrics = coarse(store, tmp_path, motion_sampler=no_motion)
    truth = ffprobe_times(out)
    assert len(result.frames) >= 4 and metrics["dropped_blurry"] == 0.0
    for frame in result.frames:
        assert (
            min(abs(t - frame.t_s) for t in truth) < 1e-4
        )  # the frame's own time, not just ±1 frame
        assert frame.id == f"f-{round(frame.t_s * 1000):06d}"
    # Index / fps would be wrong here: the clip slows down, so its last frames are seconds later
    # than at 30 fps.
    assert result.frames[-1].t_s > 6.0


def test_blurry_frames_are_removed(tmp_path: Path) -> None:
    clip(tmp_path / "source.mp4", duration=8.0, vf="gblur=sigma=20:enable='gte(t,4)'")
    store, _, _ = normalized(tmp_path / "source.mp4", tmp_path)
    result, metrics = coarse(store, tmp_path, motion_sampler=no_motion)
    assert [round(f.t_s) for f in result.frames] == [0, 2]  # 4 s and 6 s are in the blurred half
    assert metrics["dropped_blurry"] >= 2.0


def test_near_duplicate_frames_are_removed(tmp_path: Path) -> None:
    # The cut at 1.5 s gives a scene frame; the coarse frame at 2.0 s shows the same still picture.
    stills_clip(tmp_path / "source.mp4", tmp_path, [(1, 1.5), (2, 2.0)])
    store, _, _ = normalized(tmp_path / "source.mp4", tmp_path)
    result, metrics = coarse(store, tmp_path, motion_sampler=no_motion)
    assert metrics["candidates_coarse"] == 2.0 and metrics["candidates_scene"] == 1.0
    assert metrics["dropped_duplicate"] == 1.0 and metrics["dropped_blurry"] == 0.0
    assert len(result.frames) == 2
    assert result.frames[0].t_s == 0.0 and 1.4 < result.frames[1].t_s < 2.1


def test_opencv_motion_peaks_become_motion_frames(tmp_path: Path) -> None:
    """A still kitchen scene where something moves only between 3 s and 4 s."""
    pytest.importorskip("cv2")
    picture = tmp_path / "scene.png"
    block_image(3).save(picture, "PNG")
    thing = tmp_path / "thing.png"
    block_image(4, (320, 320), (8, 8)).save(thing, "PNG")
    run_ffmpeg(
        [
            "-loop",
            "1",
            "-framerate",
            "24",
            "-t",
            "8",
            "-i",
            str(picture),
            "-loop",
            "1",
            "-framerate",
            "24",
            "-t",
            "8",
            "-i",
            str(thing),
            "-filter_complex",
            "overlay=x='200+500*clip(t-3,0,1)':y=200",
            *X264,
            str(tmp_path / "source.mp4"),
        ]
    )
    store, _, out = normalized(tmp_path / "source.mp4", tmp_path)

    samples = sample_motion(out)
    moving = [m for t, m in samples if 3.2 <= t <= 4.0]
    still = [m for t, m in samples if t < 2.9 or t > 4.5]
    assert moving and still and min(moving) > 5 * max(max(still), 1e-3)

    result, metrics = coarse(store, tmp_path)  # the real sampler is the default
    assert metrics["motion_unavailable"] == 0.0
    assert metrics["motion_peaks"] >= 1.0 and metrics["motion_unmatched"] == 0.0
    motion = [f for f in result.frames if f.sampling == "motion"]
    assert motion and all(2.9 <= f.t_s <= 4.3 for f in motion)


# --- frames_dense and the three stages together -----------------------------------------------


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


def test_normalize_coarse_and_dense_together(tmp_path: Path) -> None:
    """45 s here; the 3-minute completion check is a manual run, to keep the suite quick for every
    PR."""
    clip(tmp_path / "source.mp4", duration=45.0, audio=True)
    store, _, out = normalized(tmp_path / "source.mp4", tmp_path)
    coarse(store, tmp_path, motion_sampler=no_motion)
    store.put_json(
        transcript_key(JOB),
        {
            "jobId": JOB,
            "source": "amazon-transcribe",
            "utterances": [
                utterance("u-0001", 10.0, 11.0, "दो कप चीनी डालो।"),
                utterance("u-0002", 30.0, 31.0, "पाँच मिनट तक पकाएं।"),
            ],
        },
    )
    outcome = extract_dense_frames(JOB, store=store, workdir=tmp_path / "dense", lexicon=LEXICON)

    frames = store.get_json(frames_key(JOB))
    assert 0 < len(frames) <= 240 and outcome.detail.startswith(f"{len(frames)} frames ready")
    assert [f["tS"] for f in frames] == sorted(f["tS"] for f in frames)
    assert len({f["id"] for f in frames}) == len(frames)
    truth = ffprobe_times(out)
    for f in frames:
        assert store.content_types[f["s3Key"]] == "image/jpeg"
        assert min(abs(t - f["tS"]) for t in truth) < 1e-4
    dense = [f["tS"] for f in frames if f["sampling"] == "dense"]
    assert all(
        7.0 <= t <= 14.0 or 27.0 <= t <= 34.0 for t in dense
    )  # 3 s either side of each mention
    assert any(t < 15 for t in dense) and any(t > 25 for t in dense)
