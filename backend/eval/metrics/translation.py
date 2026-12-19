"""chrF++ (as ``sacrebleu`` computes it: character order 6, word order 2, beta 2) and semantic
similarity."""

from __future__ import annotations

import string
from collections import Counter
from collections.abc import Sequence

from backend.eval.metrics.common import Embed, Json, cosines, overlap_s

CHAR_ORDER, WORD_ORDER, BETA = 6, 2, 2
_PUNCTUATION = set(string.punctuation)


def _words(text: str) -> list[str]:
    out: list[str] = []
    for w in text.split():
        if len(w) > 1 and w[-1] in _PUNCTUATION:
            out += [w[:-1], w[-1]]
        elif len(w) > 1 and w[0] in _PUNCTUATION:
            out += [w[0], w[1:]]
        else:
            out.append(w)
    return out


def _grams(items: Sequence[str], n: int) -> Counter[tuple[str, ...]]:
    return Counter(tuple(items[i : i + n]) for i in range(len(items) - n + 1))


def chrf_pp(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Corpus chrF++ in 0-100 over (hypothesis, reference) pairs."""
    if not pairs:
        return None
    totals = [[0, 0, 0] for _ in range(CHAR_ORDER + WORD_ORDER)]
    for hyp, ref in pairs:
        views = [(list("".join(hyp.split())), list("".join(ref.split())), CHAR_ORDER, 0)]
        views.append((_words(hyp), _words(ref), WORD_ORDER, CHAR_ORDER))
        for h, r, orders, offset in views:
            for n in range(1, orders + 1):
                a, b = _grams(h, n), _grams(r, n)
                slot = totals[offset + n - 1]
                slot[0] += a.total() if b else 0  # sacrebleu: no reference n-grams, no penalty
                slot[1] += b.total()
                slot[2] += (a & b).total()
    used = [(m / h, m / r) for h, r, m in totals if h and r]
    if not used:
        return 0.0
    precision = sum(x for x, _ in used) / len(used)
    recall = sum(x for _, x in used) / len(used)
    if precision + recall == 0:
        return 0.0
    return 100 * (1 + BETA**2) * precision * recall / (BETA**2 * precision + recall)


def translation_metrics(label: Json, transcript: Json, embed: Embed) -> Json:
    segments = label["transcript"]
    parts: list[list[str]] = [[] for _ in segments]
    for u in sorted(transcript["utterances"], key=lambda u: u["startS"]):
        shared = [overlap_s(u, s) for s in segments]
        if shared and max(shared) > 0:
            parts[shared.index(max(shared))].append(u.get("translationEn") or "")
    pairs = [(" ".join(p).strip(), s["english"]) for p, s in zip(parts, segments, strict=True)]
    similar = [float(cosines([h], [r], embed)[0, 0]) if h else 0.0 for h, r in pairs]
    return {
        "chrf_pp": chrf_pp(pairs),
        "translation_similarity": sum(similar) / len(similar) if similar else None,
    }
