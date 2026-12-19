"""Fuzzy lexicon candidates (docs/AI_PIPELINE.md §2.5: "lexicon candidates matched by fuzzy search,
ratio ≥ 80").

``ratio`` returns the same number as ``rapidfuzz.fuzz.ratio`` (normalized Indel similarity, 0–100):
``100 · 2·LCS(a, b) / (len(a) + len(b))``. The LCS is computed bit-parallel (Hyyrö 2004), so this
needs no compiled dependency. ``backend/tests/pipeline/test_fuzzy.py`` compares it with rapidfuzz
when rapidfuzz is installed.

Both sides are compared in ``match_key`` form (NFC, casefold, no nukta, chandrabindu → anusvara),
and a lexicon term is compared with every run of the same number of words in the text. Text shorter
than ``FUZZY_MIN_CHARS``
letters matches only exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from backend.app.pipeline.config import (
    FUZZY_MIN_CHARS,
    FUZZY_MIN_RATIO,
    MAX_CANDIDATES_PER_UTTERANCE,
)
from backend.app.pipeline.lexicon.loader import Lexicon, match_key, tokenize

Pattern = tuple[dict[str, int], int]


def _pattern(a: str) -> Pattern:
    masks: dict[str, int] = {}
    for i, ch in enumerate(a):
        masks[ch] = masks.get(ch, 0) | (1 << i)
    return masks, len(a)


def _lcs(pattern: Pattern, text: str) -> int:
    masks, size = pattern
    full = (1 << size) - 1
    v = full
    for ch in text:
        u = v & masks.get(ch, 0)
        v = ((v + u) | (v - u)) & full
    return size - v.bit_count()


def lcs_length(a: str, b: str) -> int:
    """Length of the longest common subsequence of two strings."""
    return _lcs(_pattern(a), b)


def ratio(a: str, b: str) -> float:
    """Similarity 0–100, equal to ``rapidfuzz.fuzz.ratio(a, b)``."""
    total = len(a) + len(b)
    return 100.0 if total == 0 else 200.0 * lcs_length(a, b) / total


def similar(a: str, b: str, min_ratio: float = FUZZY_MIN_RATIO) -> bool:
    """The candidate rule on two terms: equal match keys, or ratio >= min_ratio when both are long
    enough."""
    ka, kb = match_key(a), match_key(b)
    if ka == kb:
        return True
    return min(len(ka), len(kb)) >= FUZZY_MIN_CHARS and ratio(ka, kb) >= min_ratio


@dataclass(frozen=True)
class Candidate:
    lexicon_id: str
    term: str  # the lexicon's own spelling
    span: str  # exact substring of the text that matched
    start: int
    end: int
    score: float


class FuzzyIndex:
    """Lexicon terms grouped by word count and length, so only terms that could reach the threshold
    are compared."""

    def __init__(self, lexicon: Lexicon) -> None:
        self.lexicon = lexicon
        self._buckets: dict[tuple[int, int], list[tuple[str, str, str, Pattern]]] = {}
        seen: set[str] = set()
        for entry in lexicon.entries:
            for term in entry.terms:
                key = match_key(term)
                if key in seen:
                    continue
                seen.add(key)
                bucket = self._buckets.setdefault((len(key.split()), len(key)), [])
                bucket.append((key, term, entry.id, _pattern(key)))
        self._max_words = max((n for n, _ in self._buckets), default=1)

    def candidates(
        self,
        text: str,
        *,
        min_ratio: float = FUZZY_MIN_RATIO,
        limit: int = MAX_CANDIDATES_PER_UTTERANCE,
    ) -> list[Candidate]:
        """The best match per lexicon entry with ``ratio >= min_ratio``, best first, at most
        ``limit``."""
        if not 0 < min_ratio <= 100:
            raise ValueError("min_ratio must be in (0, 100]")
        tokens = tokenize(text)
        best: dict[str, Candidate] = {}
        for n in range(1, self._max_words + 1):
            for i in range(len(tokens) - n + 1):
                window = " ".join(t[2] for t in tokens[i : i + n])
                size = len(window)
                if size < FUZZY_MIN_CHARS:
                    shortest = longest = size
                else:
                    shortest = max(
                        FUZZY_MIN_CHARS, math.ceil(size * min_ratio / (200 - min_ratio) - 1e-9)
                    )
                    longest = math.floor(size * (200 - min_ratio) / min_ratio + 1e-9)
                for length in range(shortest, longest + 1):
                    for key, term, lexicon_id, pattern in self._buckets.get((n, length), ()):
                        if size < FUZZY_MIN_CHARS:
                            if key != window:
                                continue
                            score = 100.0
                        else:
                            score = 200.0 * _lcs(pattern, window) / (size + length)
                            if score < min_ratio:
                                continue
                        start, end = tokens[i][0], tokens[i + n - 1][1]
                        found = Candidate(
                            lexicon_id, term, text[start:end], start, end, round(score, 1)
                        )
                        held = best.get(lexicon_id)
                        if held is None or (found.score, -found.start) > (held.score, -held.start):
                            best[lexicon_id] = found
        ranked = sorted(best.values(), key=lambda c: (-c.score, c.start, c.lexicon_id))
        return ranked[:limit]
