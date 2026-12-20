"""A stand-in for ffmpeg / ffprobe, for tests and machines without them (``Runner`` in
media/ffmpeg.py).

A ``FakeVideo`` is a list of frames, each with its own timestamp (so variable frame rate is easy),
an image and a scene score. ``FakeFFmpeg`` answers the exact commands the media stages build:

- ffprobe prints JSON for the source or for the normalized file.
- ffmpeg with ``select='…'`` evaluates the select expression frame by frame (``t``,
  ``prev_selected_t``, ``scene``; ``+ - * /``, ``isnan gte gt lt abs between if min trunc``), writes
  each selected frame as a JPEG scaled like the real filter (768 px long edge), and logs
  ``showinfo`` lines like ffmpeg's: the input time base first, then per frame an integer ``pts`` on
  that time base and ``pts_time`` printed with ``%.6g``. When no frame
  is selected it fails, as ffmpeg does.
- ffmpeg to ``.mp4`` (normalize) or ``.flac`` writes a placeholder file.

It is a test double: it checks the commands' shape, not ffmpeg's behaviour. The real-media tests in
tests/pipeline/media/test_media_real.py run the same stages on ffmpeg itself.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter

from backend.app.pipeline.config import FRAME_LONG_EDGE, VIDEO_LONG_EDGE
from backend.app.pipeline.media.ffmpeg import ToolResult

MP4_FORMAT = "mov,mp4,m4a,3gp,3g2,mj2"
TIME_BASE = 15360  # what libx264 in MP4 uses at 30 fps: timestamps are whole multiples of 1/15360 s

# The end of ffmpeg 9.1's log when ``select`` passes no frame to an image output.
NO_FRAMES_STDERR = """\
[vf#0:0 @ 000001e9a3a3aa80] No filtered frames for output stream, trying to initialize anyway.
[vost#0:0/mjpeg @ 000001e9a3a44a00] [enc:mjpeg @ 000001e9a3987280] Could not open encoder before EOF
[vost#0:0/mjpeg @ 000001e9a3a44a00] Task finished with error: Invalid argument
Conversion failed!"""


def decoded_time(t: float) -> float:
    """The time a decoder reports for a frame shown at about ``t``: on the 1/15360 s grid, to 6
    decimals."""
    return round(round(t * TIME_BASE) / TIME_BASE, 6)


def block_image(
    seed: int,
    size: tuple[int, int] = (1280, 720),
    grid: tuple[int, int] = (16, 9),
    blur: float = 0.0,
) -> Image.Image:
    """A grid of random gray blocks: sharp edges, and a perceptual hash that differs per seed."""
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not security
    small = Image.new("RGB", grid)
    small.putdata([(v, v, v) for v in (rng.randrange(256) for _ in range(grid[0] * grid[1]))])
    img = small.resize(size, Image.Resampling.NEAREST)
    return img.filter(ImageFilter.GaussianBlur(blur)) if blur else img


@dataclass
class FakeFrame:
    t: float
    image: Image.Image
    scene: float = 0.0


@dataclass
class FakeVideo:
    frames: list[FakeFrame]
    width: int = 1280
    height: int = 720
    video_codec: str = "h264"
    audio_codec: str | None = "aac"
    container: str = MP4_FORMAT
    rotation: int = 0
    video_start_s: float = 0.0
    format_start_s: float = 0.0
    duration_s: float | None = None

    @property
    def duration(self) -> float:
        if self.duration_s is not None:
            return self.duration_s
        return self.frames[-1].t + 1 / 30 if self.frames else 0.0

    def probe_json(self) -> dict[str, Any]:
        video: dict[str, Any] = {
            "index": 0,
            "codec_type": "video",
            "codec_name": self.video_codec,
            "width": self.width,
            "height": self.height,
            "avg_frame_rate": "30/1",
            "start_time": f"{self.video_start_s:.6f}",
            "duration": f"{self.duration:.6f}",
            "disposition": {"attached_pic": 0},
        }
        if self.rotation:
            video["side_data_list"] = [
                {"side_data_type": "Display Matrix", "rotation": self.rotation}
            ]
        streams = [video]
        if self.audio_codec:
            streams.append(
                {
                    "index": 1,
                    "codec_type": "audio",
                    "codec_name": self.audio_codec,
                    "start_time": "0.000000",
                    "duration": f"{self.duration:.6f}",
                }
            )
        return {
            "streams": streams,
            "format": {
                "format_name": self.container,
                "duration": f"{self.duration:.6f}",
                "start_time": f"{self.format_start_s:.6f}",
            },
        }

    def normalized(self) -> FakeVideo:
        w, h = (
            (self.height, self.width)
            if abs(self.rotation) % 180 == 90
            else (self.width, self.height)
        )
        scale = min(1.0, VIDEO_LONG_EDGE / max(w, h))
        return FakeVideo(
            self.frames,
            width=round(w * scale / 2) * 2,
            height=round(h * scale / 2) * 2,
            video_codec="h264",
            audio_codec="aac" if self.audio_codec else None,
            video_start_s=self.video_start_s,
            format_start_s=self.format_start_s,
            duration_s=self.duration_s,
        )


# --- the select-expression evaluator
# ---------------------------------------------------------------

_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d*)?(?:e[-+]?\d+)?)|([A-Za-z_]\w*)|(.))")
_FUNCS: dict[str, Callable[..., float]] = {
    "isnan": lambda x: float(x != x),
    "gte": lambda a, b: float(a >= b),
    "gt": lambda a, b: float(a > b),
    "lt": lambda a, b: float(a < b),
    "abs": abs,
    "between": lambda x, a, b: float(a <= x <= b),
    "if": lambda c, a, b: a if c else b,
    "min": min,
    "trunc": lambda x: float(int(x)),
}


def evaluate(expr: str, env: dict[str, float]) -> float:
    tokens = [m.group(0).strip() for m in _TOKEN.finditer(expr) if m.group(0).strip()]
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take(expected: str | None = None) -> str:
        nonlocal pos
        tok = peek()
        if tok is None or (expected is not None and tok != expected):
            raise ValueError(f"bad expression near {tok!r} in {expr!r}")
        pos += 1
        return tok

    def factor() -> float:
        tok = take()
        if tok == "(":
            value = add()
            take(")")
            return value
        if tok == "-":
            return -factor()
        if tok[0].isdigit():
            return float(tok)
        if peek() == "(":
            take("(")
            args = [add()]
            while peek() == ",":
                take(",")
                args.append(add())
            take(")")
            return float(_FUNCS[tok](*args))
        return env[tok]

    def mul() -> float:
        value = factor()
        while peek() in ("*", "/"):
            value = value * factor() if take() == "*" else value / factor()
        return value

    def add() -> float:
        value = mul()
        while peek() in ("+", "-"):
            value = value + mul() if take() == "+" else value - mul()
        return value

    out = add()
    if pos != len(tokens):
        raise ValueError(f"trailing tokens in {expr!r}")
    return out


# --- the runner
# -------------------------------------------------------------------------------------


@dataclass
class FakeFFmpeg:
    source: FakeVideo
    fail: Callable[[Sequence[str]], ToolResult | None] = lambda args: None
    calls: list[list[str]] = field(default_factory=list)

    def video_for(self, path: str) -> FakeVideo:
        return self.source if Path(path).name.startswith("source") else self.source.normalized()

    def __call__(self, args: Sequence[str], timeout: float) -> ToolResult:
        self.calls.append(list(args))
        failed = self.fail(args)
        if failed is not None:
            return failed
        if Path(args[0]).name.startswith("ffprobe"):
            return ToolResult(0, json.dumps(self.video_for(args[-1]).probe_json()), "")
        source = self.video_for(args[list(args).index("-i") + 1])
        out = args[-1]
        if "-vf" in args and "select=" in args[list(args).index("-vf") + 1]:
            return self._extract(source, args[list(args).index("-vf") + 1], out)
        Path(out).write_bytes(b"fLaC fake" if out.endswith(".flac") else b"fake mp4")
        return ToolResult(0, "", "")

    def _extract(self, video: FakeVideo, graph: str, pattern: str) -> ToolResult:
        match = re.match(r"select='([^']*)',", graph)
        if match is None or not graph.endswith(",showinfo"):
            return ToolResult(1, "", "Error parsing filtergraph")
        lines = [
            "Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'in.mp4':",
            f"[Parsed_showinfo_2 @ 000001d2c4f0a1c0] config in time_base: 1/{TIME_BASE}, "
            "frame_rate: 30/1",
            f"[Parsed_showinfo_2 @ 000001d2c4f0a1c0] config out time_base: 1/{TIME_BASE}, "
            "frame_rate: 30/1",
        ]
        prev = float("nan")
        n = 0
        for frame in video.frames:
            pts = round(frame.t * TIME_BASE)
            t = pts / TIME_BASE
            if not evaluate(
                match.group(1), {"t": t, "prev_selected_t": prev, "scene": frame.scene}
            ):
                continue
            prev = t
            img = frame.image
            scale = FRAME_LONG_EDGE / max(img.size)
            img.resize((round(img.width * scale / 2) * 2, round(img.height * scale / 2) * 2)).save(
                pattern.replace("%05d", f"{n + 1:05d}"), "JPEG", quality=90
            )
            lines.append(
                f"[Parsed_showinfo_2 @ 000001d2c4f0a1c0] n:{n:4d} pts:{pts:7d} pts_time:{t:<8.6g}"
                f" duration:    512 duration_time:0.0333333 fmt:yuvj420p cl:left sar:1/1 s:768x432"
                f" i:P iskey:0 type:P checksum:5E1A0C2B plane_checksum:[1 2 3] mean:[90 128 128]"
            )
            lines.append(
                "[Parsed_showinfo_2 @ 000001d2c4f0a1c0]   color_range:pc color_space:bt470bg"
            )
            n += 1
        if n == 0:
            return ToolResult(1, "", "\n".join(lines + [NO_FRAMES_STDERR]))
        return ToolResult(0, "", "\n".join(lines + [f"frame={n} fps=0.0 q=3.0 Lsize=N/A"]))
