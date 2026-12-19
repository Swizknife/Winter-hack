"""ffprobe a video and check it against the allow-list (AI_PIPELINE §2.1; SECURITY.md row 9).

M2's upload check at ``start`` may reuse ``probe`` and ``check_allowed``; the normalize stage runs
them again on
the stored object, because the uploaded bytes are untrusted.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.pipeline.config import (
    ALLOWED_AUDIO_CODECS,
    ALLOWED_CONTAINERS,
    ALLOWED_VIDEO_CODECS,
    FFPROBE_TIMEOUT_S,
)
from backend.app.pipeline.context import StageError
from backend.app.pipeline.media.ffmpeg import Runner, ToolError, run_tool


@dataclass(frozen=True)
class VideoStream:
    index: int
    codec: str
    width: int
    height: int
    rotation: int  # degrees, as the display matrix gives it (0, 90, -90, 180)
    start_s: float  # stream start_time; 0 when ffprobe gives none
    avg_fps: float | None


@dataclass(frozen=True)
class AudioStream:
    index: int
    codec: str


@dataclass(frozen=True)
class MediaProbe:
    containers: frozenset[str]
    duration_s: float
    start_s: float  # format start_time: ffmpeg's ``t`` counts from here
    video: VideoStream | None
    audio: AudioStream | None

    @property
    def has_audio(self) -> bool:
        return self.audio is not None

    @property
    def display_size(self) -> tuple[int, int]:
        """Width and height as shown, after rotation (ffmpeg rotates while normalizing)."""
        if self.video is None:
            return (0, 0)
        if abs(self.video.rotation) % 180 == 90:
            return (self.video.height, self.video.width)
        return (self.video.width, self.video.height)


def probe_cmd(path: Path, *, ffprobe: str = "ffprobe") -> list[str]:
    return [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]


def _float(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _int(value: Any) -> int:
    out = _float(value)
    return int(out) if out is not None else 0


def _rate(value: Any) -> float | None:
    if not isinstance(value, str) or "/" not in value:
        return None
    num, den = (_float(part) for part in value.split("/", 1))
    return num / den if num and den else None


def _rotation(stream: dict[str, Any]) -> int:
    for side in stream.get("side_data_list") or []:
        if isinstance(side, dict) and "rotation" in side:
            return _int(side["rotation"])
    return _int((stream.get("tags") or {}).get("rotate"))


def parse_probe(data: dict[str, Any]) -> MediaProbe:
    """Read ffprobe's JSON. Cover art (an attached picture) is not the video stream."""
    fmt = data.get("format") or {}
    streams = [s for s in data.get("streams") or [] if isinstance(s, dict)]
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    durations = [_float(fmt.get("duration"))] + [
        _float(s.get("duration")) for s in (video, audio) if s
    ]
    duration = next((d for d in durations if d is not None and d > 0), 0.0)
    return MediaProbe(
        containers=frozenset(str(fmt.get("format_name") or "").split(",")) - {""},
        duration_s=duration,
        start_s=_float(fmt.get("start_time")) or 0.0,
        video=None
        if video is None
        else VideoStream(
            index=_int(video.get("index")),
            codec=str(video.get("codec_name") or ""),
            width=_int(video.get("width")),
            height=_int(video.get("height")),
            rotation=_rotation(video),
            start_s=_float(video.get("start_time")) or 0.0,
            avg_fps=_rate(video.get("avg_frame_rate")),
        ),
        audio=None
        if audio is None
        else AudioStream(index=_int(audio.get("index")), codec=str(audio.get("codec_name") or "")),
    )


def probe(path: Path, runner: Runner, *, ffprobe: str = "ffprobe") -> MediaProbe:
    """ffprobe ``path``. Raises ``ToolError`` when ffprobe fails or prints something that is not
    JSON."""
    result = run_tool(probe_cmd(path, ffprobe=ffprobe), FFPROBE_TIMEOUT_S, runner)
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ToolError("ffprobe", "output is not JSON") from exc
    if not isinstance(data, dict):
        raise ToolError("ffprobe", "output is not a JSON object")
    return parse_probe(data)


def check_allowed(info: MediaProbe, *, min_duration_s: float, max_duration_s: float) -> None:
    """Raise the contract's 422 codes (INTEGRATION_CONTRACT §7) for a file outside the
    allow-list."""
    if not info.containers & ALLOWED_CONTAINERS or info.video is None or info.video.width <= 0:
        raise StageError(
            "invalid_media",
            False,
            "This file is not a video we can read. Please upload an MP4 or MOV.",
        )
    if info.video.codec not in ALLOWED_VIDEO_CODECS:
        raise StageError(
            "unsupported_codec",
            False,
            "This video uses a format we can't process. Please upload an H.264 or HEVC video.",
            log_detail=f"video codec {info.video.codec[:32]}",
        )
    if info.audio is not None and info.audio.codec not in ALLOWED_AUDIO_CODECS:
        raise StageError(
            "unsupported_codec",
            False,
            "This video's sound uses a format we can't process. Please re-export it as MP4.",
            log_detail=f"audio codec {info.audio.codec[:32]}",
        )
    if info.duration_s < min_duration_s:
        raise StageError(
            "media_too_short",
            False,
            f"This video is shorter than {min_duration_s:.0f} seconds. Please upload a longer one.",
        )
    if info.duration_s > max_duration_s:
        raise StageError(
            "media_too_long",
            False,
            f"This video is longer than {max_duration_s / 60:g} minutes. Please upload a "
            "shorter one.",
        )
