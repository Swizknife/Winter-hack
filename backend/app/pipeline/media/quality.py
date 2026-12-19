"""Frame quality measures (AI_PIPELINE §2.3): sharpness and perceptual hash. numpy + Pillow only.

- ``sharpness`` is the variance of the Laplacian, computed like ``cv2.Laplacian(gray, cv2.CV_64F).var()``
  (3×3 kernel, reflect-101 border). Grayscale comes from Pillow's ``convert("L")`` (ITU-R 601 weights).
- ``phash`` is the same algorithm as ``imagehash.phash``: 32×32 Lanczos resize, 2-D DCT-II, the 8×8 lowest
  frequencies against their median. 64 bits.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

HASH_SIZE = 8
HIGHFREQ_FACTOR = 4

Gray = NDArray[np.float64]


def load_gray(path: Path) -> tuple[Gray, tuple[int, int]]:
    """The image as a float64 grayscale array, and its (width, height)."""
    with Image.open(path) as img:
        gray = img.convert("L")
        return np.asarray(gray, dtype=np.float64), gray.size


def laplacian_variance(gray: Gray) -> float:
    if gray.ndim != 2 or min(gray.shape) < 2:
        raise ValueError("need a 2-D image of at least 2×2 pixels")
    p = np.pad(gray, 1, mode="reflect")
    lap = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4.0 * p[1:-1, 1:-1]
    return float(lap.var())


@lru_cache(maxsize=4)
def _dct_matrix(n: int) -> Gray:
    k = np.arange(n).reshape(-1, 1)
    i = np.arange(n).reshape(1, -1)
    return 2.0 * np.cos(np.pi * k * (2 * i + 1) / (2 * n))      # scipy.fft.dct type II, norm=None


def phash(gray: Gray) -> int:
    size = HASH_SIZE * HIGHFREQ_FACTOR
    img = Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8))
    img = img.resize((size, size), Image.Resampling.LANCZOS)
    pixels = np.asarray(img, dtype=np.float64)
    m = _dct_matrix(size)
    low = (m @ pixels @ m.T)[:HASH_SIZE, :HASH_SIZE]
    bits = (low > np.median(low)).flatten()
    out = 0
    for bit in bits:
        out = (out << 1) | int(bit)
    return out


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def phash_hex(value: int) -> str:
    return f"{value:016x}"
