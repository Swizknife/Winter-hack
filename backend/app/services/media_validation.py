"""Upload validation for POST /jobs and POST /jobs/{id}/start (API.md §2.2-§2.3). Owner: M2.

ffprobe runs with an argument list (never a shell) and a 10 s timeout, on a server-generated
presigned GET. Neither the URL nor ffprobe's stderr is ever logged (it can contain the URL).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess  # noqa: S404 - argument list only, no shell
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.core.logging import get_logger

log = get_logger("andaaz.media")

PROBE_TIMEOUT_S = 10
VIDEO_CODECS = frozenset({"h264", "hevc", "mpeg4", "vp9"})
AUDIO_CODECS = frozenset({"aac", "mp3", "opus"})  # plus any pcm_*
_EXT = {"video/mp4": "mp4", "video/quicktime": "mov"}
_SAFE = re.compile(r"[^A-Za-z0-9._ -]")


@dataclass(frozen=True)
class ProbeResult:
    duration_s: float | None
    video_codec: str | None
    audio_codec: str | None


Prober = Callable[[str], ProbeResult]


def sanitize_filename(name: str) -> str:
    """Basename only, characters [A-Za-z0-9._ -], at most 200 chars; display only."""
    base = re.split(r"[\\/]", name)[-1]
    clean = _SAFE.sub("_", base).strip(" .")[:200]
    return clean or "video"


def source_key(job_id: str, content_type: str) -> str:
    return f"jobs/{job_id}/source/original.{_EXT[content_type]}"


def _invalid() -> ApiError:
    return ApiError(ErrorCode.INVALID_MEDIA, "We couldn't read this video.")


def ffprobe(url: str) -> ProbeResult:
    """Probe a media URL with ffprobe. Raises invalid_media if it cannot be read."""
    exe = shutil.which("ffprobe")
    if exe is None:
        log.error("ffprobe not installed")
        raise ApiError(ErrorCode.INTERNAL_ERROR, "Video checking is unavailable.", retryable=True)
    cmd = [
        exe,
        "-v",
        "error",
        "-protocol_whitelist",
        "file,http,https,tcp,tls,crypto",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        url,
    ]
    try:
        done = subprocess.run(  # noqa: S603 - fixed executable, argument list, no shell
            cmd, capture_output=True, timeout=PROBE_TIMEOUT_S, check=False
        )
    except subprocess.TimeoutExpired:
        log.warning("ffprobe timed out")
        raise _invalid() from None
    if done.returncode != 0:
        log.info("ffprobe rejected media", extra={"returncode": done.returncode})
        raise _invalid()
    try:
        data: dict[str, Any] = json.loads(done.stdout)
    except ValueError:
        raise _invalid() from None
    return parse_probe(data)


def parse_probe(data: dict[str, Any]) -> ProbeResult:
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise _invalid()
    try:
        duration = float(data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        duration = None
    return ProbeResult(
        duration_s=duration,
        video_codec=str(video.get("codec_name") or "") or None,
        audio_codec=str(audio.get("codec_name") or "") or None if audio else None,
    )


def check_probe(result: ProbeResult, *, min_s: int, max_s: int) -> None:
    """Codec allow-list and duration limits. A missing audio track is allowed."""
    if result.video_codec not in VIDEO_CODECS:
        raise ApiError(ErrorCode.UNSUPPORTED_CODEC, "This video format isn't supported.")
    audio = result.audio_codec
    if audio is not None and audio not in AUDIO_CODECS and not audio.startswith("pcm_"):
        raise ApiError(ErrorCode.UNSUPPORTED_CODEC, "This audio format isn't supported.")
    if result.duration_s is None:
        raise _invalid()
    if result.duration_s < min_s:
        raise ApiError(ErrorCode.MEDIA_TOO_SHORT, f"Videos must be at least {min_s} seconds.")
    if result.duration_s > max_s:
        raise ApiError(ErrorCode.MEDIA_TOO_LONG, f"Videos must be at most {max_s} seconds.")
