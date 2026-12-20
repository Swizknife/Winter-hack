"""Unit tests for media/: ffmpeg helpers, probe, quality measures, motion peaks (no ffmpeg
needed)."""

from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from backend.app.pipeline.context import StageError
from backend.app.pipeline.fakes.ffmpeg import FakeFrame, FakeVideo, block_image, evaluate
from backend.app.pipeline.media.ffmpeg import (
    ToolError,
    ToolResult,
    coarse_select,
    extract_cmd,
    parse_showinfo,
    run_tool,
    scene_select,
    subprocess_runner,
    times_select,
    windows_select,
)
from backend.app.pipeline.media.motion import MotionUnavailable, motion_peaks, sample_motion
from backend.app.pipeline.media.normalize import audio_cmd, normalize_cmd, video_scale
from backend.app.pipeline.media.probe import check_allowed, parse_probe, probe
from backend.app.pipeline.media.quality import (
    _dct_matrix,
    hamming,
    laplacian_variance,
    load_gray,
    phash,
    phash_hex,
)

# --- ffmpeg helpers
# --------------------------------------------------------------------------------

SHOWINFO = """\
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'normalized.mp4':
[Parsed_showinfo_2 @ 0000020a8c6f2d40] config in time_base: 1/15360, frame_rate: 30/1
[Parsed_showinfo_2 @ 0000020a8c6f2d40] n:   0 pts:      0 pts_time:0       duration:    512 fmt:yuvj420p s:768x432
[Parsed_showinfo_2 @ 0000020a8c6f2d40]   color_range:pc color_space:bt470bg
[Parsed_showinfo_2 @ 0000020a8c6f2d40] n:   1 pts:  31232 pts_time:2.03333 duration:    512 fmt:yuvj420p
[Parsed_showinfo_2 @ 0000020a8c6f2d40] n:   2 pts:1896960 pts_time:123.5   duration:    512 fmt:yuvj420p
[Parsed_showinfo_2 @ 0000020a8c6f2d40] n:   3 pts:      1 pts_time:6.5e-05 duration:    512 fmt:yuvj420p
frame=    4 fps=0.0 q=3.0 Lsize=N/A time=00:02:03.50 bitrate=N/A speed= 120x
"""  # noqa: E501 - real ffmpeg output


def test_showinfo_gives_the_exact_pts_of_each_frame_in_order() -> None:
    # pts × time base: 31232/15360 = 2.0333333…, where pts_time printed only "2.03333".
    assert parse_showinfo(SHOWINFO) == [0.0, 2.033333, 123.5, 6.5e-05]
    assert parse_showinfo("frame=0 fps=0.0") == []


def test_showinfo_without_a_time_base_falls_back_to_pts_time() -> None:
    lines = "\n".join(line for line in SHOWINFO.splitlines() if "time_base" not in line)
    assert parse_showinfo(lines) == [0.0, 2.03333, 123.5, 6.5e-05]


def test_showinfo_out_of_order_frame_is_an_error() -> None:
    lines = SHOWINFO.replace("n:   1 ", "n:   7 ")
    with pytest.raises(ToolError, match="out of order"):
        parse_showinfo(lines)


def test_select_expressions() -> None:
    nan = float("nan")
    assert coarse_select(2.0) == "isnan(prev_selected_t)+gte(t-prev_selected_t,2)"
    assert scene_select(0.3) == "gt(scene,0.3)"
    assert (
        times_select([1.5, 20.033333], 0.004)
        == "lt(abs(t-1.500000),0.004)+lt(abs(t-20.033333),0.004)"
    )
    sel = windows_select([(1.0, 3.0), (10.0, 12.5)], 0.5)
    assert sel == (
        "(between(t,1.000,3.000)+between(t,10.000,12.500))"
        "*(isnan(prev_selected_t)+gte(t-prev_selected_t,0.5))"
    )
    assert evaluate(sel, {"t": 2.0, "prev_selected_t": nan}) == 1.0
    assert evaluate(sel, {"t": 2.2, "prev_selected_t": 2.0}) == 0.0
    assert evaluate(sel, {"t": 5.0, "prev_selected_t": nan}) == 0.0
    assert evaluate("-(2*3)+abs(-1)-1", {}) == -6.0
    with pytest.raises(ValueError):
        evaluate("gt(1,", {})


def test_extract_cmd_uses_showinfo_and_never_a_frame_rate(tmp_path: Path) -> None:
    args = extract_cmd(tmp_path / "in.mp4", "gt(scene,0.3)", tmp_path / "s_%05d.jpg")
    vf = args[args.index("-vf") + 1]
    assert vf.startswith("select='gt(scene,0.3)',scale=") and vf.endswith(",showinfo")
    assert "768" in vf and "-r" not in args
    assert args[args.index("-fps_mode") + 1] == "passthrough"
    assert (
        args[args.index("-enc_time_base") + 1] == "1:90000"
    )  # frames closer than 1/fps keep their own time
    assert args[:2] == ["ffmpeg", "-hide_banner"] and args[-1].endswith("s_%05d.jpg")


def test_run_tool_failure_hides_paths() -> None:
    def failing(args: Any, timeout: float) -> ToolResult:
        return ToolResult(
            1,
            "",
            "some banner\nC:\\Users\\me\\job\\source.mp4: "
            "Invalid data found when processing input\n",
        )

    with pytest.raises(ToolError) as info:
        run_tool(["ffprobe", "x"], 1.0, failing)
    assert info.value.reason == "exit 1: <path>: Invalid data found when processing input"
    assert "Users" not in str(info.value)

    def failing_posix(args: Any, timeout: float) -> ToolResult:
        return ToolResult(183, "", "/tmp/jobs/j1/source.mov: moov atom not found")  # noqa: S108 - sample text

    with pytest.raises(ToolError, match=r"exit 183: <path>: moov atom not found$"):
        run_tool(["ffmpeg"], 1.0, failing_posix)

    spaced = "C:\\Users\\BIT PATNA\\job dir\\source.mp4"

    def failing_spaces(args: Any, timeout: float) -> ToolResult:
        return ToolResult(1, "", f"{spaced}: Invalid data found when processing input")

    with pytest.raises(ToolError) as info:
        run_tool(["ffprobe", "-v", "error", spaced], 1.0, failing_spaces)
    assert info.value.reason == "exit 1: <path>: Invalid data found when processing input"


def test_subprocess_runner_missing_tool_and_timeout() -> None:
    with pytest.raises(ToolError) as missing:
        subprocess_runner(["andaaz-no-such-tool-xyz", "-version"], 5.0)
    assert missing.value.reason == "not installed" and not missing.value.timed_out
    with pytest.raises(ToolError) as slow:
        subprocess_runner([sys.executable, "-c", "import time; time.sleep(5)"], 0.3)
    assert slow.value.timed_out
    done = subprocess_runner(
        [sys.executable, "-c", "import sys; print('ok'); print('err', file=sys.stderr)"], 10.0
    )
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (0, "ok", "err")


# --- probe ----------------------------------------------------------------------------------------


def iphone_probe() -> dict[str, Any]:
    """The shape of ``ffprobe -show_streams -show_format -of json`` for a portrait phone video."""
    return {
        "streams": [
            {
                "index": 0,
                "codec_name": "hevc",
                "codec_type": "video",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "16380/547",
                "start_time": "0.000000",
                "duration": "65.633333",
                "disposition": {"attached_pic": 0},
                "tags": {
                    "creation_time": "2026-11-02T08:15:00.000000Z",
                    "handler_name": "Core Media Video",
                },
                "side_data_list": [
                    {"side_data_type": "Display Matrix", "displaymatrix": "...", "rotation": -90}
                ],
            },
            {
                "index": 1,
                "codec_name": "aac",
                "codec_type": "audio",
                "sample_rate": "44100",
                "channels": 2,
                "start_time": "0.000000",
                "duration": "65.643991",
            },
            {"index": 2, "codec_type": "data", "codec_tag_string": "mebx"},
        ],
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "duration": "65.643991",
            "start_time": "0.000000",
            "tags": {"com.apple.quicktime.location.ISO6709": "+12.3456+076.5432+000.000/"},
        },
    }


def test_probe_reads_a_phone_video() -> None:
    info = parse_probe(iphone_probe())
    assert info.containers == {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}
    assert info.video is not None and info.audio is not None
    assert (info.video.index, info.video.codec, info.video.rotation) == (0, "hevc", -90)
    assert info.video.avg_fps == pytest.approx(29.945, abs=1e-3)
    assert info.display_size == (1080, 1920)
    assert info.duration_s == pytest.approx(65.643991)
    assert info.has_audio and info.audio.index == 1
    check_allowed(info, min_duration_s=30, max_duration_s=300)


def test_probe_skips_cover_art_and_handles_missing_fields() -> None:
    data = {
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "mjpeg",
                "width": 300,
                "height": 300,
                "disposition": {"attached_pic": 1},
            },
            {
                "index": 1,
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1280,
                "height": 720,
                "tags": {"rotate": "180"},
                "duration": "40.0",
                "avg_frame_rate": "0/0",
            },
        ],
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "N/A"},
    }
    info = parse_probe(data)
    assert info.video is not None and (info.video.index, info.video.codec, info.video.rotation) == (
        1,
        "h264",
        180,
    )
    assert info.duration_s == 40.0 and info.audio is None and not info.has_audio
    assert info.video.avg_fps is None and info.display_size == (1280, 720)
    assert parse_probe({}).video is None and parse_probe({}).duration_s == 0.0


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"format_name": "matroska,webm"}, "invalid_media"),
        ({"video": None}, "invalid_media"),
        ({"video_codec": "prores"}, "unsupported_codec"),
        ({"video_codec": "theora"}, "unsupported_codec"),
        ({"audio_codec": "wmav2"}, "unsupported_codec"),
        ({"duration": "29.9"}, "media_too_short"),
        ({"duration": "300.5"}, "media_too_long"),
    ],
)
def test_allow_list(change: dict[str, Any], code: str) -> None:
    data = iphone_probe()
    if "format_name" in change:
        data["format"]["format_name"] = change["format_name"]
    if "video" in change:
        data["streams"] = data["streams"][1:]
    if "video_codec" in change:
        data["streams"][0]["codec_name"] = change["video_codec"]
    if "audio_codec" in change:
        data["streams"][1]["codec_name"] = change["audio_codec"]
    if "duration" in change:
        data["format"]["duration"] = change["duration"]
    with pytest.raises(StageError) as info:
        check_allowed(parse_probe(data), min_duration_s=30, max_duration_s=300)
    assert (info.value.code, info.value.retryable) == (code, False)
    assert "codec" not in info.value.message.lower() or code == "unsupported_codec"


def test_allow_list_bounds_are_inclusive() -> None:
    for duration in ("30", "300"):
        data = iphone_probe()
        data["format"]["duration"] = duration
        check_allowed(parse_probe(data), min_duration_s=30, max_duration_s=300)


def test_probe_rejects_output_that_is_not_json(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match="not JSON"):
        probe(tmp_path / "x.mp4", lambda args, timeout: ToolResult(0, "garbage", ""))
    with pytest.raises(ToolError, match="not a JSON object"):
        probe(tmp_path / "x.mp4", lambda args, timeout: ToolResult(0, "[1]", ""))
    seen: list[float] = []

    def ok(args: Any, timeout: float) -> ToolResult:
        seen.append(timeout)
        return ToolResult(0, json.dumps(iphone_probe()), "")

    assert probe(tmp_path / "x.mp4", ok).duration_s > 65 and seen == [10.0]


def test_normalize_command() -> None:
    info = parse_probe(iphone_probe())
    args = normalize_cmd(Path("source.mov"), Path("normalized.mp4"), info)
    joined = " ".join(args)
    for flag in (
        "-c:v libx264",
        "-preset veryfast",
        "-crf 23",
        "-pix_fmt yuv420p",
        "-c:a aac",
        "-ac 1",
        "-ar 44100",
        "-movflags +faststart",
        "-fps_mode vfr -enc_time_base 1:90000",
        "-map_metadata -1",
        "-map 0:0",
        "-map 0:1",
    ):
        assert flag in joined, flag
    assert "-r" not in args and args[-1] == "normalized.mp4"
    assert args[args.index("-vf") + 1] == video_scale()
    no_audio = parse_probe({**iphone_probe(), "streams": iphone_probe()["streams"][:1]})
    silent = normalize_cmd(Path("source.mov"), Path("normalized.mp4"), no_audio)
    assert "-c:a" not in silent and "0:1" not in silent
    flac = audio_cmd(Path("normalized.mp4"), Path("audio.flac"))
    assert " ".join(flac).endswith("-vn -ac 1 -ar 16000 -c:a flac audio.flac")


def scaled_size(iw: int, ih: int) -> tuple[int, int]:
    """Evaluate ``video_scale()`` the way the scale filter does: a negative side keeps the aspect
    ratio, even."""
    expr = video_scale().removeprefix("scale=")
    w_part, h_part = expr.split(":h=")
    w_expr, h_expr = w_part.removeprefix("w=").strip("'"), h_part.strip("'")
    env = {"iw": float(iw), "ih": float(ih)}
    w, h = evaluate(w_expr, env), evaluate(h_expr, env)
    if w < 0:
        w = round(h * iw / ih / 2) * 2
    if h < 0:
        h = round(w * ih / iw / 2) * 2
    return int(w), int(h)


@pytest.mark.parametrize(
    ("source", "want"),
    [
        ((1920, 1080), (1280, 720)),
        ((1080, 1920), (720, 1280)),
        ((3840, 2160), (1280, 720)),
        ((1280, 720), (1280, 720)),
        ((640, 360), (640, 360)),
        ((641, 361), (640, 360)),
        ((1080, 1080), (1080, 1080)),
    ],
)
def test_video_scale_keeps_the_long_edge_at_most_1280_and_never_upscales(
    source: tuple[int, int], want: tuple[int, int]
) -> None:
    assert scaled_size(*source) == want


# --- quality --------------------------------------------------------------------------------------


def laplacian_reference(img: np.ndarray) -> float:
    """Direct 3×3 convolution with a reflect-101 border, pixel by pixel (cv2.BORDER_DEFAULT)."""
    h, w = img.shape

    def px(y: int, x: int) -> float:
        y = -y if y < 0 else (2 * (h - 1) - y if y >= h else y)
        x = -x if x < 0 else (2 * (w - 1) - x if x >= w else x)
        return float(img[y, x])

    out = [
        [px(y - 1, x) + px(y + 1, x) + px(y, x - 1) + px(y, x + 1) - 4 * px(y, x) for x in range(w)]
        for y in range(h)
    ]
    return float(np.var(np.array(out)))


def test_laplacian_variance_matches_a_direct_convolution() -> None:
    rng = np.random.default_rng(7)
    for shape in [(2, 2), (7, 9), (16, 5)]:
        img = rng.integers(0, 256, size=shape).astype(np.float64)
        assert laplacian_variance(img) == pytest.approx(laplacian_reference(img), rel=1e-12)
    assert laplacian_variance(np.full((10, 10), 128.0)) == 0.0
    with pytest.raises(ValueError):
        laplacian_variance(np.zeros((1, 5)))


def test_laplacian_variance_matches_opencv_when_installed() -> None:
    cv2 = pytest.importorskip("cv2")
    img = np.random.default_rng(3).integers(0, 256, size=(40, 60)).astype(np.uint8)
    assert laplacian_variance(img.astype(np.float64)) == pytest.approx(
        cv2.Laplacian(img, cv2.CV_64F).var()
    )


def jpeg_gray(img: Image.Image, tmp_path: Path, name: str) -> np.ndarray:
    path = tmp_path / name
    img.save(path, "JPEG", quality=90)
    return load_gray(path)[0]


def test_sharp_and_blurred_frames_fall_either_side_of_the_threshold(tmp_path: Path) -> None:
    sharp = jpeg_gray(block_image(1, (768, 432)), tmp_path, "sharp.jpg")
    blurred = jpeg_gray(block_image(1, (768, 432), blur=6), tmp_path, "blur.jpg")
    assert laplacian_variance(sharp) > 300 and laplacian_variance(blurred) < 60


def test_dct_matrix_matches_scipy() -> None:
    fft = pytest.importorskip("scipy.fft")
    x = np.random.default_rng(1).random((32, 32))
    m = _dct_matrix(32)
    assert np.allclose(m @ x @ m.T, fft.dct(fft.dct(x, axis=0), axis=1))


def test_phash_matches_imagehash_when_installed(tmp_path: Path) -> None:
    imagehash = pytest.importorskip("imagehash")
    img = block_image(11, (768, 432))
    gray = jpeg_gray(img, tmp_path, "a.jpg")
    with Image.open(tmp_path / "a.jpg") as opened:
        assert phash_hex(phash(gray)) == str(imagehash.phash(opened))


def test_phash_near_duplicates_and_distinct_frames(tmp_path: Path) -> None:
    base = block_image(5, (1280, 720))
    a = phash(jpeg_gray(base, tmp_path, "a.jpg"))
    b = phash(jpeg_gray(base.resize((768, 432)), tmp_path, "b.jpg"))
    brighter = base.point(lambda v: min(255, v + 12))
    c = phash(jpeg_gray(brighter, tmp_path, "c.jpg"))
    assert hamming(a, a) == 0 and hamming(a, b) <= 2 and hamming(a, c) <= 6
    hashes = [
        phash(jpeg_gray(block_image(seed, (768, 432)), tmp_path, f"{seed}.jpg"))
        for seed in range(20, 32)
    ]
    assert min(hamming(x, y) for i, x in enumerate(hashes) for y in hashes[i + 1 :]) > 6
    assert len(phash_hex(a)) == 16 and 0 <= a < 2**64


def test_load_gray_reads_size_and_converts_colour(tmp_path: Path) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (6, 4), (255, 0, 0)).save(buf, "PNG")
    (tmp_path / "red.png").write_bytes(buf.getvalue())
    gray, size = load_gray(tmp_path / "red.png")
    assert size == (6, 4) and gray.shape == (4, 6) and float(gray[0, 0]) == 76.0  # 255 * 299 / 1000


# --- motion ---------------------------------------------------------------------------------------


def test_motion_peaks_are_local_maxima_above_the_90th_percentile() -> None:
    mags = [1.0] * 29
    mags[3], mags[12], mags[13] = 9.0, 8.0, 8.0  # 90th percentile = 2.4
    samples = [(round(i * 0.25, 2), m) for i, m in enumerate(mags)]
    assert motion_peaks(samples) == [0.75, 3.0]  # the plateau at 3.0–3.25 gives its first sample
    few = [(i * 0.25, m) for i, m in enumerate([1.0] * 17 + [8.0, 8.0, 9.0])]
    assert motion_peaks(few) == [4.75]  # 90th percentile = 8: only what is strictly above it
    assert motion_peaks([(0.0, 5.0), (0.25, 5.0), (0.5, 5.0), (0.75, 5.0)]) == []
    assert motion_peaks([(0.0, 1.0), (0.25, 9.0)]) == []
    rising = [(i * 0.25, float(i)) for i in range(20)]
    assert motion_peaks(rising) == [4.75]  # the last sample can be a peak


def test_motion_peaks_with_random_samples_obey_the_definition() -> None:
    rng = random.Random(4)  # noqa: S311 - seeded test data, not security
    for _ in range(200):
        samples = [
            (i * 0.25, rng.choice([0.5, 1.0, 2.0, 3.0, 7.0])) for i in range(rng.randrange(3, 40))
        ]
        peaks = set(motion_peaks(samples))
        threshold = float(np.percentile([m for _, m in samples], 90))
        for i, (t, m) in enumerate(samples):
            left = i == 0 or m > samples[i - 1][1]
            right = i == len(samples) - 1 or m >= samples[i + 1][1]
            assert (t in peaks) == (m > threshold and left and right)


def test_sample_motion_without_opencv_is_unavailable(tmp_path: Path) -> None:
    try:
        import cv2  # noqa: F401
    except ImportError:
        with pytest.raises(MotionUnavailable, match="not installed"):
            sample_motion(tmp_path / "x.mp4")
    else:
        with pytest.raises(MotionUnavailable, match="could not open"):
            sample_motion(tmp_path / "missing.mp4")


def test_fake_video_normalizes_like_the_real_filter() -> None:
    portrait = FakeVideo(
        [FakeFrame(0.0, block_image(1))],
        width=1920,
        height=1080,
        rotation=-90,
        video_codec="hevc",
        audio_codec=None,
    )
    norm = portrait.normalized()
    assert (norm.width, norm.height, norm.video_codec, norm.audio_codec, norm.rotation) == (
        720,
        1280,
        "h264",
        None,
        0,
    )
