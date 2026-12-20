"""Build the Amazon Transcribe hi-IN custom vocabulary table from the domain lexicon (owner: Member
3).

    python scripts/build_vocabulary.py --out andaaz-cooking-hi.txt     # write the table
    python scripts/build_vocabulary.py --check                         # validate only (CI); exit 1
    on a problem

The table follows the AWS rules checked on 2026-12-18
(https://docs.aws.amazon.com/transcribe/latest/dg/custom-vocabulary-create-table.html,
https://docs.aws.amazon.com/transcribe/latest/dg/charsets.html#char-hindi,
https://docs.aws.amazon.com/transcribe/latest/dg/custom-vocabulary.html):
- four tab-separated columns ``Phrase SoundsLike IPA DisplayAs``; SoundsLike and IPA are no longer
  supported and
  stay empty;
- ``Phrase``: no spaces (words joined by ``-``), no digits, no leading or trailing ``-``, no ``--``,
  only the Hindi character set (precomposed ड़ ढ़ ज़; the nukta sign itself is not allowed; क़ ख़ ग़
  फ़ य़ ऩ ऱ are mapped
  to their base letters, as Transcribe does);
- ``DisplayAs``: the phrase with spaces, for multi-word terms only;
- each entry at most 256 characters, the file at most 50 KB, saved as plain UTF-8 text.

Only the Devanagari spellings (``hi_deva``) go in: the vocabulary is attached to hi-IN only
(``LanguageIdSettings`` in docs/AI_PIPELINE.md §2.2), and its character set has no Latin letters.

Creating the vocabulary in AWS (upload to the private bucket, then ``CreateVocabulary`` /
``UpdateVocabulary`` named ``TRANSCRIBE_VOCABULARY_NAME``, default ``andaaz-cooking-hi``,
LanguageCode ``hi-IN``) is a setup step run with the team's AWS profile; this script makes no AWS
call.
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from backend.app.pipeline.lexicon.loader import DEFAULT_PATH, Lexicon, LexiconError, load_lexicon  # noqa: E402

HEADER = "Phrase\tSoundsLike\tIPA\tDisplayAs"
MAX_ENTRY_CHARS = 256
MAX_FILE_BYTES = 50_000  # "50 Kb" in the AWS docs; the smaller reading is used

# Hindi character set for the Phrase column (AWS charsets page): hyphen, period and these Devanagari
# code points.
ALLOWED = frozenset(
    "-."
    + "".join(
        chr(c)
        for c in (
            0x0901,
            0x0902,
            0x0903,
            *range(0x0905, 0x090C),  # अ … ऋ
            0x090F,
            0x0910,
            0x0911,  # ए ऐ ऑ
            *range(0x0913, 0x0929),  # ओ औ क … न
            *range(0x092A, 0x0931),  # प … र
            0x0932,
            *range(0x0935, 0x093A),  # ल, व श ष स ह
            *range(0x093E, 0x0944),  # ा … ृ
            0x0945,
            0x0947,
            0x0948,
            0x0949,
            0x094B,
            0x094C,
            0x094D,
            0x095B,
            0x095C,
            0x095D,  # ज़ ड़ ढ़
        )
    )
)
NUKTA = "\u093c"
_COMPOSE = {"\u091c" + NUKTA: "\u095b", "\u0921" + NUKTA: "\u095c", "\u0922" + NUKTA: "\u095d"}
# Transcribe maps these to their base letters; after NFC they are base + nukta.
_NUKTA_DROPPED_AFTER = frozenset("\u0915\u0916\u0917\u092b\u092f\u0928\u0930")  # क ख ग फ य न र


class VocabularyError(ValueError):
    """A lexicon term cannot be written in the hi-IN vocabulary."""


def to_transcribe_hi(term: str) -> str:
    """Devanagari term → Transcribe hi-IN form with spaces (precomposed ड़ ढ़ ज़, no nukta sign)."""
    s = unicodedata.normalize("NFC", term).replace("\u200c", "").replace("\u200d", "")
    for pair, single in _COMPOSE.items():
        s = s.replace(pair, single)
    out: list[str] = []
    for i, ch in enumerate(s):
        if ch == NUKTA:
            if i == 0 or s[i - 1] not in _NUKTA_DROPPED_AFTER:
                raise VocabularyError(
                    f"{term!r}: nukta after {s[i - 1 : i]!r} has no Transcribe form"
                )
            continue
        out.append(ch)
    words = "".join(out).split()
    bad = sorted({ch for w in words for ch in w if ch not in ALLOWED})
    if bad:
        raise VocabularyError(
            f"{term!r}: characters not in the hi-IN set: {[f'U+{ord(c):04X}' for c in bad]}"
        )
    return " ".join(words)


def phrase_row(term: str) -> tuple[str, str]:
    """(Phrase, DisplayAs) for one term, checked against the Phrase rules."""
    display = to_transcribe_hi(term)
    phrase = display.replace(" ", "-")
    if not phrase or phrase[0] in "-.'" or phrase[-1] in "-'" or "--" in phrase or ".." in phrase:
        raise VocabularyError(f"{term!r}: phrase {phrase!r} breaks the hyphen/period rules")
    if "." in phrase:
        raise VocabularyError(f"{term!r}: periods are only for acronyms")
    if len(phrase) > MAX_ENTRY_CHARS:
        raise VocabularyError(f"{term!r}: longer than {MAX_ENTRY_CHARS} characters")
    return phrase, (display if " " in display else "")


def build_rows(lexicon: Lexicon) -> list[tuple[str, str]]:
    """All rows in lexicon order, one per distinct phrase. Raises VocabularyError listing every bad
    term."""
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    problems: list[str] = []
    for entry in lexicon.entries:
        for term in entry.hi_deva:
            try:
                phrase, display = phrase_row(term)
            except VocabularyError as exc:
                problems.append(f"{entry.id}: {exc}")
                continue
            if phrase not in seen:
                seen.add(phrase)
                rows.append((phrase, display))
    if problems:
        raise VocabularyError("; ".join(problems))
    return rows


def render(rows: list[tuple[str, str]]) -> str:
    text = "\n".join([HEADER, *(f"{p}\t\t\t{d}" for p, d in rows)]) + "\n"
    size = len(text.encode("utf-8"))
    if size > MAX_FILE_BYTES:
        raise VocabularyError(f"vocabulary is {size} bytes; the limit is {MAX_FILE_BYTES}")
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lexicon", type=Path, default=DEFAULT_PATH)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="write the table here")
    group.add_argument("--check", action="store_true", help="validate only")
    args = ap.parse_args(argv)
    try:
        text = render(build_rows(load_lexicon(args.lexicon)))
    except (LexiconError, VocabularyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    rows = text.count("\n") - 1
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(text.encode("utf-8"))
    print(
        f"{rows} phrases, {len(text.encode('utf-8'))} bytes"
        + (f" -> {args.out}" if args.out else ""),
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
