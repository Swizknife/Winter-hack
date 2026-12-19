"""Motion candidates (AI_PIPELINE §2.3): Farneback optical flow at about 4 fps, peaks above the 90th
percentile.

- OpenCV is imported only when motion is sampled, so the rest of the pipeline (and its tests) runs
  without it. Without OpenCV, ``sample_motion`` raises ``MotionUnavailable`` and the stage goes on
  with coarse and scene frames.
- The video is read in order with ``grab()`` and only every ~0.25 s frame is decoded into an image
  (the md says to seek with ``CAP_PROP_POS_MSEC``; seeking re-decodes from the previous keyframe
  each time, which is much slower and can land on a different frame). The time of each frame is
  ``CAP_PROP_POS_MSEC`` read after it is grabbed.
- OpenCV counts time from the video stream's start; ffmpeg's ``t`` counts from the file's start. The
  caller adds ``video.start_s - start_s`` from ffprobe before matching the times to ffmpeg frames.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from backend.app.pipeline.config import MOTION_PERCENTILE, MOTION_SAMPLE_FPS, MOTION_WIDTH

MotionSample = tuple[float, float]  # (seconds, mean flow magnitude in pixels at MOTION_WIDTH)
MotionSampler = Callable[[Path], list[MotionSample]]


class MotionUnavailable(Exception):
    """OpenCV is missing or could not open the video."""


def sample_motion(
    video: Path, *, fps: float = MOTION_SAMPLE_FPS, width: int = MOTION_WIDTH
) -> list[MotionSample]:
    try:
        import cv2  # type: ignore[import-not-found, unused-ignore]
    except ImportError as exc:
        raise MotionUnavailable("OpenCV is not installed") from exc
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise MotionUnavailable("OpenCV could not open the video")
    step = 1.0 / fps
    out: list[MotionSample] = []
    prev = None
    next_t = 0.0
    try:
        while cap.grab():
            t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            if t + 1e-6 < next_t:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            small = cv2.resize(
                frame, (width, max(2, round(h * width / w))), interpolation=cv2.INTER_AREA
            )
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            if prev is not None:
                flow = cv2.calcOpticalFlowFarneback(prev, gray, None, 0.5, 3, 15, 3, 5, 1.2, 0)
                magnitude = np.hypot(flow[..., 0], flow[..., 1])
                out.append((round(t, 6), float(magnitude.mean())))
            prev = gray
            next_t = t + step
    finally:
        cap.release()
    return out


def motion_peaks(
    samples: Sequence[MotionSample], percentile: float = MOTION_PERCENTILE
) -> list[float]:
    """Times of local maxima whose magnitude is above the ``percentile`` of all samples.

    A peak is higher than the sample before it and at least as high as the one after it (so a
    plateau gives its first sample). A video with no change in motion gives no peaks.
    """
    if len(samples) < 3:
        return []
    mags = [m for _, m in samples]
    threshold = float(np.percentile(mags, percentile))
    peaks: list[float] = []
    for i, (t, m) in enumerate(samples):
        if m <= threshold:
            continue
        if (i == 0 or m > mags[i - 1]) and (i == len(mags) - 1 or m >= mags[i + 1]):
            peaks.append(t)
    return peaks
