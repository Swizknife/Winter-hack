from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.services.media_validation import (
    ProbeResult,
    check_probe,
    ffprobe,
    parse_probe,
    sanitize_filename,
)


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("dadi-halwa.mp4", "dadi-halwa.mp4"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\video.mov", "video.mov"),
        ("गाजर हलवा.mp4", "____ ____.mp4"),
        ("...", "video"),
        ("a" * 300 + ".mp4", "a" * 200),
    ],
)
def test_sanitize_filename(raw: str, clean: str) -> None:
    assert sanitize_filename(raw) == clean


def test_parse_probe() -> None:
    data = {
        "streams": [
            {"codec_type": "video", "codec_name": "h264"},
            {"codec_type": "audio", "codec_name": "aac"},
        ],
        "format": {"duration": "61.250000"},
    }
    assert parse_probe(data) == ProbeResult(61.25, "h264", "aac")
    assert parse_probe({"streams": [{"codec_type": "video", "codec_name": "vp9"}]}) == (
        ProbeResult(None, "vp9", None)
    )
    with pytest.raises(ApiError) as e:
        parse_probe({"streams": [{"codec_type": "audio", "codec_name": "aac"}]})
    assert e.value.code is ErrorCode.INVALID_MEDIA


@pytest.mark.parametrize("audio", ["aac", "mp3", "opus", "pcm_s16le", None])
def test_allowed_audio(audio: str | None) -> None:
    check_probe(ProbeResult(60.0, "h264", audio), min_s=30, max_s=300)


@pytest.mark.parametrize("video", ["h264", "hevc", "mpeg4", "vp9"])
def test_allowed_video(video: str) -> None:
    check_probe(ProbeResult(30.0, video, "aac"), min_s=30, max_s=300)  # boundaries inclusive
    check_probe(ProbeResult(300.0, video, "aac"), min_s=30, max_s=300)


ffmpeg_missing = shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None


@pytest.mark.skipif(ffmpeg_missing, reason="ffmpeg/ffprobe not installed")
def test_real_ffprobe_on_generated_video(tmp_path: Path) -> None:
    out = tmp_path / "clip.mp4"
    subprocess.run(  # noqa: S603
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=2:size=64x64:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-shortest",
            str(out),
        ],
        check=True,
        timeout=60,
    )
    result = ffprobe(str(out))
    assert result.video_codec == "h264" and result.audio_codec == "aac"
    assert result.duration_s is not None and 1.5 < result.duration_s < 2.5


@pytest.mark.skipif(ffmpeg_missing, reason="ffmpeg/ffprobe not installed")
def test_real_ffprobe_rejects_fake_video(tmp_path: Path) -> None:
    fake = tmp_path / "fake.mp4"
    fake.write_text("this is not a video")
    with pytest.raises(ApiError) as e:
        ffprobe(str(fake))
    assert e.value.code is ErrorCode.INVALID_MEDIA
