"""WER, CER and cooking-term recall.

Texts are folded first: NFC, case, nukta and chandrabindu, punctuation, Devanagari digits.
Romanized cooking words are folded through the lexicon ("gajar" = "गाजर"). EVALUATION.md names
``indic-transliteration`` for that, but it expects a formal scheme and turns everyday spellings
such as "gajar" into "गजर". The edit distance is ``jiwer``'s.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Sequence

from backend.app.pipeline.lexicon.loader import Lexicon, match_key
from backend.eval.metrics.common import Json, overlap_s, ratio

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def fold(text: str, lexicon: Lexicon) -> str:
    for m in sorted(lexicon.find_in_text(text), key=lambda m: -m.start):
        spelling = m.entry.hi_deva[0] if m.entry.hi_deva else m.entry.en
        text = text[: m.start] + spelling + text[m.end :]
    text = match_key(text).translate(_DIGITS)
    return " ".join("".join(" " if unicodedata.category(c)[0] in "PS" else c for c in text).split())


def edits(ref: Sequence[str], hyp: Sequence[str]) -> int:
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        last, row[0] = row[0], i
        for j, h in enumerate(hyp, start=1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (r != h))
    return row[-1]


def asr_metrics(label: Json, transcript: Json, lexicon: Lexicon) -> Json:
    segments = sorted(label["transcript"], key=lambda s: s["startS"])
    heard = [
        u
        for u in sorted(transcript["utterances"], key=lambda u: u["startS"])
        if any(overlap_s(u, s) > 0 for s in segments)
    ]
    ref = fold(" ".join(s["original"] for s in segments), lexicon)
    hyp = fold(" ".join(u["textOriginal"] for u in heard), lexicon)

    def terms(texts: list[str]) -> Counter[str]:
        return Counter(
            m.entry.id for t in texts for m in lexicon.find_in_text(t) if m.entry.category != "unit"
        )

    wanted = terms([s["original"] for s in segments])
    got = terms([u.get("textCorrected") or u["textOriginal"] for u in heard])
    return {
        "wer": ratio(edits(ref.split(), hyp.split()), len(ref.split())),
        "cer": ratio(edits(ref, hyp), len(ref)),
        "cooking_term_recall": ratio((wanted & got).total(), wanted.total()),
    }
