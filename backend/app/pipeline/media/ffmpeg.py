"""Running ffmpeg / ffprobe, and reading frame timestamps from ``showinfo`` (docs/AI_PIPELINE.md
§2.3).

- Every call is an argument list (never a shell string) with a timeout (SECURITY.md row 15), made
  through a ``Runner`` so tests can check the exact arguments without ffmpeg installed.
- Frame times come only from ``showinfo`` (its ``pts`` and time base, or ``pts_time``). Never index
  / fps.
- Needs ffmpeg ≥ 5.1 (``-fps_mode``) with libx264 and the ``showinfo``, ``select`` and ``scale``
  filters.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from backend.app.pipeline.config import FFMPEG_TIMEOUT_S, FRAME_LONG_EDGE, JPEG_QSCALE


@dataclass(frozen=True)
class ToolResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], float], ToolResult]

# ffmpeg's default encoder clock ticks once per 1/frame-rate, so frames closer together than that (a
# phone's variable frame rate) are moved, dropped, or rejected as "Invalid pts". 90 kHz is fine
# enough for any camera.
ENCODER_TIME_BASE = ("-enc_time_base", "1:90000")


class ToolError(Exception):
    """ffmpeg or ffprobe failed, timed out or is missing. ``reason`` is short and holds no paths."""

    def __init__(self, tool: str, reason: str, *, timed_out: bool = False) -> None:
        super().__init__(f"{tool}: {reason}")
        self.tool = tool
        self.reason = reason
        self.timed_out = timed_out


def subprocess_runner(args: Sequence[str], timeout: float) -> ToolResult:
    try:
        done = subprocess.run(  # noqa: S603 - argument list, no shell
            list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolError(
            Path(args[0]).name, f"timed out after {timeout:.0f} s", timed_out=True
        ) from exc
    except FileNotFoundError as exc:
        raise ToolError(Path(args[0]).name, "not installed") from exc
    return ToolResult(done.returncode, done.stdout, done.stderr)


def tool_error(args: Sequence[str], result: ToolResult) -> ToolError:
    lines = [line for line in result.stderr.splitlines() if line.strip()]
    # The last line names the problem. File paths are cut so they never reach logs or users: first
    # the paths we passed (which may hold spaces), then anything else that looks like one.
    last = lines[-1] if lines else "no output"
    for arg in sorted(args[1:], key=len, reverse=True):
        if ("/" in arg or "\\" in arg) and len(arg) > 2:
            last = last.replace(arg, "<path>")
    last = re.sub(r"[A-Za-z]:\\[^\s:]+|(?<![\w<])/[^\s:]+", "<path>", last)[:200]
    return ToolError(Path(args[0]).name, f"exit {result.returncode}: {last}")


def run_tool(args: Sequence[str], timeout: float, runner: Runner) -> ToolResult:
    result = runner(args, timeout)
    if result.returncode != 0:
        raise tool_error(args, result)
    return result


# --- showinfo ------------------------------------------------------------------------------------

_SHOWINFO = re.compile(
    r"showinfo.*?\bn:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:\s*(-?\d+(?:\.\d+)?(?:e[-+]?\d+)?)"
)
_TIME_BASE = re.compile(r"showinfo.*?config in time_base:\s*(\d+)/(\d+)")


def parse_showinfo(stderr: str) -> list[float]:
    """The presentation time of each frame that passed ``showinfo``, in output order (frame ``n`` is
    file n+1).

    ``pts_time`` is printed with only six significant digits (``%.6g``), so after 100 s it is
    rounded to the millisecond. When showinfo has logged its input time base, the time is the exact
    integer ``pts`` times that time base instead; otherwise ``pts_time`` is used. Either way it
    comes from the decoded frame, never index / fps.
    """
    time_base: tuple[int, int] | None = None
    times: list[float] = []
    for line in stderr.splitlines():
        tb = _TIME_BASE.search(line)
        if tb is not None and int(tb.group(2)) > 0:
            time_base = (int(tb.group(1)), int(tb.group(2)))
            continue
        m = _SHOWINFO.search(line)
        if m is None:
            continue
        if int(m.group(1)) != len(times):
            raise ToolError(
                "ffmpeg", f"showinfo frame {m.group(1)} out of order (expected {len(times)})"
            )
        exact = int(m.group(2)) * time_base[0] / time_base[1] if time_base else float(m.group(3))
        times.append(round(exact, 6))
    return times


# --- filter expressions --------------------------------------------------------------------------


def scale_long_edge(edge: int) -> str:
    """Scale so the long edge is ``edge`` px and the other side keeps the aspect ratio (even)."""
    return f"scale=w='if(gte(iw,ih),{edge},-2)':h='if(gte(iw,ih),-2,{edge})'"


def coarse_select(interval_s: float) -> str:
    return f"isnan(prev_selected_t)+gte(t-prev_selected_t,{interval_s:g})"


def scene_select(threshold: float) -> str:
    return f"gt(scene,{threshold:g})"


def times_select(times: Sequence[float], tolerance_s: float) -> str:
    """The frames whose PTS is within ``tolerance_s`` of one of ``times``."""
    return "+".join(f"lt(abs(t-{t:.6f}),{tolerance_s:g})" for t in times)


def windows_select(windows: Sequence[tuple[float, float]], interval_s: float) -> str:
    """One frame every ``interval_s`` inside the windows (which must not overlap)."""
    inside = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in windows)
    return f"({inside})*({coarse_select(interval_s)})"


def extract_cmd(video: Path, select: str, pattern: Path, *, ffmpeg: str = "ffmpeg") -> list[str]:
    """ffmpeg arguments that write the selected frames as JPEGs (long edge 768) and log each one's
    PTS."""
    graph = f"select='{select}',{scale_long_edge(FRAME_LONG_EDGE)},showinfo"
    # passthrough (the md has vfr): vfr may drop a frame showinfo already logged, which would break
    # the pairing of files and timestamps. The image muxer ignores timestamps, so passthrough writes
    # exactly one file per line.
    return [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "info",
        "-i",
        str(video),
        "-an",
        "-sn",
        "-dn",
        "-vf",
        graph,
        "-fps_mode",
        "passthrough",
        *ENCODER_TIME_BASE,
        "-q:v",
        str(JPEG_QSCALE),
        str(pattern),
    ]


@dataclass(frozen=True)
class Extracted:
    t_s: float
    path: Path


def extract_frames(
    video: Path,
    select: str,
    out_dir: Path,
    prefix: str,
    runner: Runner,
    *,
    timeout: float = FFMPEG_TIMEOUT_S,
    ffmpeg: str = "ffmpeg",
) -> list[Extracted]:
    """Run one extraction pass. Each JPEG is paired with the PTS ``showinfo`` logged for it."""
    if not select:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob(f"{prefix}_*.jpg"):  # from an earlier try of this stage
        stale.unlink()
    args = extract_cmd(video, select, out_dir / f"{prefix}_%05d.jpg", ffmpeg=ffmpeg)
    result = runner(args, timeout)
    if result.returncode != 0:
        # libavfilter prints this and then fails to open the image encoder with no frame to size it
        # from: a ``select`` that truly matched nothing in this clip, not a tool failure.
        if "no filtered frames for output stream" in result.stderr.lower():
            return []
        raise tool_error(args, result)
    times = parse_showinfo(result.stderr)
    files = sorted(out_dir.glob(f"{prefix}_*.jpg"))
    if len(files) != len(times):
        raise ToolError("ffmpeg", f"{len(files)} frames written but {len(times)} timestamps logged")
    return [Extracted(t, out_dir / f"{prefix}_{i + 1:05d}.jpg") for i, t in enumerate(times)]
