"""The score of one (utterance, observation) pair (docs/AI_PIPELINE.md §2.7)::

    score = w_t · temporal + w_s · cos(text(u), text(o)) + w_x · cos(text(u), image(o)) + w_l · lexicon_match

Each part is in [0, 1]: a cosine below zero counts as zero. In ``temporal`` mode (the ``ALIGN_MODE`` baseline) the score
is the temporal part alone.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.pipeline.alignment.weights import Weights
from app.pipeline.embeddings.cache import Vector
from app.pipeline.schemas.alignment import AlignMode


@dataclass(frozen=True)
class Speech:
    id: str
    start_s: float
    end_s: float
    text: str                          # what is embedded: the translation, else the corrected text, else the original
    lexicon_ids: frozenset[str]        # ingredients the cook mentioned
    has_content: bool                  # something about cooking was said, or we cannot tell (see stage.py)
    confidence: float | None
    text_original: str
    translation_en: str | None


@dataclass(frozen=True)
class Seen:
    id: str
    start_s: float
    end_s: float
    kind: str
    lexicon_id: str | None
    description: str
    confidence: float
    frame_id: str                      # the sharpest of its frames: the one compared with the speech
    frame_key: str
    frame_t_s: float


@dataclass(frozen=True)
class Parts:
    temporal: float
    text_text: float
    cross_modal: float
    lexicon: float


def gap_s(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Seconds between two time ranges; 0 when they overlap or touch."""
    return max(0.0, a_start - b_end, b_start - a_end)


def temporal(u: Speech, o: Seen, pad_s: float) -> float | None:
    """1 when the ranges overlap or touch, falling to 0 at ``pad_s`` apart; None when they are further apart."""
    gap = gap_s(u.start_s, u.end_s, o.start_s, o.end_s)
    return None if gap > pad_s else 1.0 - gap / pad_s


def cosine(a: Vector | None, b: Vector | None) -> float:
    """Cosine similarity clipped to [0, 1]; 0 when either vector is missing or has no length."""
    if a is None or b is None:
        return 0.0
    norm = float(np.linalg.norm(a) * np.linalg.norm(b))
    return 0.0 if norm == 0.0 else min(1.0, max(0.0, float(np.dot(a, b)) / norm))


def lexicon_match(u: Speech, o: Seen) -> float:
    return 1.0 if o.lexicon_id is not None and o.lexicon_id in u.lexicon_ids else 0.0


def ingredient_conflict(u: Speech, o: Seen) -> bool:
    """The cook named ingredients, the picture shows a known one, and it is not among them. With the default weights a
    pair that overlaps in time reaches ``ALIGN_MIN_SCORE`` on time alone, so such pairs do get matched; they are marked
    in ``alignment.json`` for the validator (milk poured while the cook talks about sugar, or butter taken for ghee)."""
    return o.lexicon_id is not None and bool(u.lexicon_ids) and o.lexicon_id not in u.lexicon_ids


def combine(weights: Weights, mode: AlignMode, parts: Parts) -> float:
    if mode == "temporal":
        return round(parts.temporal, 6)
    total = (weights.w_t * parts.temporal + weights.w_s * parts.text_text + weights.w_x * parts.cross_modal
             + weights.w_l * parts.lexicon)
    return round(min(1.0, max(0.0, total)), 6)
