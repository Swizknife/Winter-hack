"""The ``normalize`` stage (docs/AI_PIPELINE.md §2.1): one canonical timeline for every later stage.

- ffprobe the source and check it against the allow-list again (the upload is untrusted).
- ffmpeg it to ``media/normalized.mp4``: H.264 (yuv420p) / AAC mono, long edge ≤1280,
  ``+faststart``, metadata (such as a phone's GPS tags) stripped. No ``-r``: ``-fps_mode vfr`` keeps
  each frame's source timestamp. (ffmpeg's default for MP4 is constant frame rate, which would
  duplicate and drop frames of a variable-frame-rate video.)
- ``media/audio.flac`` (16 kHz mono) from normalized.mp4, when there is an audio track. Without one,
  the stage sets ``no_audio`` in its metrics and the transcribe stage skips (it is called with
  ``has_audio`` False).
- audio.flac is uploaded before normalized.mp4, so an existing normalized.mp4 means this stage
  finished.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from backend.app.pipeline.config import (
    FFMPEG_TIMEOUT_S,
    MAX_DURATION_S,
    MIN_DURATION_S,
    VIDEO_LONG_EDGE,
)
from backend.app.pipeline.context import StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import SOURCE_EXTENSIONS, audio_key, normalized_key, source_key
from backend.app.pipeline.media.ffmpeg import (
    ENCODER_TIME_BASE,
    Runner,
    ToolError,
    run_tool,
    subprocess_runner,
)
from backend.app.pipeline.media.probe import MediaProbe, check_allowed, probe


class MediaStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) the media stages use."""

    def get_json(self, key: str) -> Any: ...
    def put_json(self, key: str, obj: Any) -> None: ...
    def put_file(self, key: str, path: Path, content_type: str) -> None: ...
    def download(self, key: str, path: Path) -> None: ...
    def exists(self, key: str) -> bool: ...


def video_scale(edge: int = VIDEO_LONG_EDGE) -> str:
    """Long edge at most ``edge`` (never upscaled), the other side keeping the aspect ratio, both
    even."""
    return (
        f"scale=w='if(gte(iw,ih),min({edge},trunc(iw/2)*2),-2)'"
        f":h='if(gte(iw,ih),-2,min({edge},trunc(ih/2)*2))'"
    )


def normalize_cmd(
    source: Path, out: Path, info: MediaProbe, *, ffmpeg: str = "ffmpeg"
) -> list[str]:
    assert info.video is not None
    args = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-map",
        f"0:{info.video.index}",
    ]
    if info.audio is not None:
        args += ["-map", f"0:{info.audio.index}"]
    args += [
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-sn",
        "-dn",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-vf",
        video_scale(),
        "-fps_mode",
        "vfr",
        *ENCODER_TIME_BASE,
    ]
    if info.audio is not None:
        args += ["-c:a", "aac", "-ac", "1", "-ar", "44100"]
    return args + ["-movflags", "+faststart", str(out)]


def audio_cmd(normalized: Path, out: Path, *, ffmpeg: str = "ffmpeg") -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(normalized),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "flac",
        str(out),
    ]


def tool_failure(exc: ToolError, *, decoding: bool) -> StageError:
    if exc.timed_out:
        return StageError(
            "processing_failed",
            True,
            "Preparing the video took too long. Please try again.",
            log_detail=str(exc),
        )
    if exc.reason == "not installed":
        return StageError(
            "processing_failed",
            False,
            "The video service is not set up correctly.",
            log_detail=str(exc),
        )
    if decoding:
        return StageError(
            "invalid_media",
            False,
            "This video could not be read. Please try another file.",
            log_detail=str(exc),
        )
    return StageError(
        "processing_failed",
        True,
        "Preparing the video failed. Please try again.",
        log_detail=str(exc),
    )


def _check_output(info: MediaProbe, source: MediaProbe) -> None:
    """The normalized file must play: H.264 video, AAC audio when the source had sound, a
    duration."""
    ok = (
        info.video is not None
        and info.video.codec == "h264"
        and info.duration_s > 0
        and max(info.display_size) <= VIDEO_LONG_EDGE
        and (info.audio is not None and info.audio.codec == "aac") == source.has_audio
    )
    if not ok:
        raise StageError(
            "processing_failed",
            True,
            "Preparing the video failed. Please try again.",
            log_detail="normalized.mp4 failed its probe check",
        )


def normalize_job_media(
    job_id: str,
    *,
    store: MediaStore,
    workdir: Path,
    content_type: str,
    runner: Runner = subprocess_runner,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    min_duration_s: float = MIN_DURATION_S,
    max_duration_s: float = MAX_DURATION_S,
    timeout_s: float = FFMPEG_TIMEOUT_S,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """The whole ``normalize`` stage. ``run_normalize(ctx)`` will call it once M2's StageContext
    exists."""
    out_key = normalized_key(job_id)
    if store.exists(out_key):
        has_audio = store.exists(audio_key(job_id))
        reused = [audio_key(job_id), out_key] if has_audio else [out_key]
        return StageOutcome(
            reused,
            "The video was already prepared.",
            {"reused": 1.0, "no_audio": 0.0 if has_audio else 1.0},
        )
    if content_type not in SOURCE_EXTENSIONS:
        raise StageError(
            "invalid_media",
            False,
            "This file is not a video we can read. Please upload an MP4 or MOV.",
        )
    began = clock()
    workdir.mkdir(parents=True, exist_ok=True)
    source = workdir / f"source.{SOURCE_EXTENSIONS[content_type]}"
    store.download(source_key(job_id, content_type), source)

    try:
        info = probe(source, runner, ffprobe=ffprobe)
    except ToolError as exc:
        raise tool_failure(exc, decoding=True) from exc
    check_allowed(info, min_duration_s=min_duration_s, max_duration_s=max_duration_s)
    if cancelled():
        raise StageCancelled()

    normalized = workdir / "normalized.mp4"
    try:
        run_tool(normalize_cmd(source, normalized, info, ffmpeg=ffmpeg), timeout_s, runner)
    except ToolError as exc:
        raise tool_failure(exc, decoding=True) from exc
    try:
        result = probe(normalized, runner, ffprobe=ffprobe)
    except ToolError as exc:
        raise tool_failure(exc, decoding=False) from exc
    _check_output(result, info)

    keys: list[str] = []
    if info.has_audio:
        if cancelled():
            raise StageCancelled()
        flac = workdir / "audio.flac"
        try:
            run_tool(audio_cmd(normalized, flac, ffmpeg=ffmpeg), timeout_s, runner)
        except ToolError as exc:
            raise tool_failure(exc, decoding=False) from exc
        store.put_file(audio_key(job_id), flac, "audio/flac")
        keys.append(audio_key(job_id))
    store.put_file(out_key, normalized, "video/mp4")
    keys.append(out_key)

    width, height = result.display_size
    minutes, seconds = divmod(round(result.duration_s), 60)
    detail = f"Video prepared ({minutes}:{seconds:02d}, {width}×{height})."
    if not info.has_audio:
        detail += " It has no sound, so the recipe will come from what is shown."
    assert info.video is not None
    return StageOutcome(
        keys,
        detail,
        {
            "duration_s": round(result.duration_s, 3),
            "width": float(width),
            "height": float(height),
            "rotation_deg": float(info.video.rotation),
            "source_fps": round(info.video.avg_fps or 0.0, 3),
            "no_audio": 0.0 if info.has_audio else 1.0,
            "latency_s": round(clock() - began, 3),
        },
    )
