"""Load and check ``ingredients.yaml``; look terms up exactly (fuzzy matching lives in
speech_normalize).

Uses (docs/AI_PIPELINE.md, docs/MODEL_STRATEGY.md §5):
- ``frames_dense``: ``find_in_text`` gives the utterances that mention an ingredient (keyword match
  on
  ``text_original``, before any model runs).
- ``speech_normalize`` post-check: ``has_variant`` rejects a correction whose ``to`` term is not a
  variant of the
  lexicon ID it names.
- ``scripts/build_vocabulary.py``: the ``hi_deva`` terms become the Transcribe custom vocabulary.

Matching is exact on a *match key*: NFC, case-folded, zero-width joiners removed, nukta dropped,
chandrabindu folded to anusvara, whitespace collapsed. So "प्याज" matches "प्याज़" and "पाँच"
matches "पांच". The stored
terms keep their spelling.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped, unused-ignore]

DEFAULT_PATH = Path(__file__).with_name("ingredients.yaml")

CATEGORIES = frozenset(
    {
        "vegetable",
        "fruit",
        "herb",
        "spice",
        "dairy",
        "grain",
        "flour",
        "pulse",
        "nut_seed",
        "oil_fat",
        "sweetener",
        "condiment",
        "leavener",
        "liquid",
        "protein",
        "other",
        "unit",
    }
)
# INTEGRATION_CONTRACT.md §3, vague units.
VAGUE_UNITS = frozenset(
    {
        "spoonful",
        "handful",
        "pinch",
        "katori",
        "glass",
        "cup_unspecified",
        "ladle",
        "as_needed",
        "thoda_sa",
    }
)
FIELDS = ("id", "en", "hi_deva", "romanized", "category", "typical_vague_units")

_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ROMAN_RE = re.compile(r"^[a-z]+(?: [a-z]+)*$")
_EN_RE = re.compile(r"^[a-z][a-z ()-]*[a-z)]$")
_DEVA_WORD = "\u0900-\u0963\u0970-\u097f"  # Devanagari without danda and digits
_DEVA_RE = re.compile(rf"^[{_DEVA_WORD}]+(?: [{_DEVA_WORD}]+)*$")
_TOKEN_RE = re.compile(rf"[{_DEVA_WORD}\u200c\u200d]+|[A-Za-z]+")


class LexiconError(ValueError):
    """``ingredients.yaml`` breaks a rule. The message lists every problem found."""


@dataclass(frozen=True)
class LexiconEntry:
    id: str
    en: str
    hi_deva: tuple[str, ...]
    romanized: tuple[str, ...]
    category: str
    typical_vague_units: tuple[str, ...]

    @property
    def terms(self) -> tuple[str, ...]:
        """Every surface form: English name, Devanagari spellings, romanized forms."""
        return (self.en, *self.hi_deva, *self.romanized)


@dataclass(frozen=True)
class LexiconMatch:
    span: str  # exact substring of the input text
    start: int
    end: int
    entry: LexiconEntry


def match_key(term: str) -> str:
    """The form two spellings are compared in (see the module docstring)."""
    s = unicodedata.normalize("NFC", term).casefold()
    s = (
        s.replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\u093c", "")
        .replace("\u0901", "\u0902")
    )
    return " ".join(s.split())


def tokenize(text: str) -> list[tuple[int, int, str]]:
    """Word tokens of ``text`` as (start, end, match key). Digits and punctuation are not words."""
    return [(m.start(), m.end(), match_key(m.group())) for m in _TOKEN_RE.finditer(text)]


class Lexicon:
    def __init__(self, entries: Iterable[LexiconEntry], version: int) -> None:
        self.version = version
        self.entries: tuple[LexiconEntry, ...] = tuple(entries)
        self._by_id = {e.id: e for e in self.entries}
        self._by_key: dict[str, LexiconEntry] = {}
        for e in self.entries:
            for t in e.terms:
                self._by_key.setdefault(match_key(t), e)
        self._max_tokens = max((len(k.split()) for k in self._by_key), default=1)

    def __len__(self) -> int:
        return len(self.entries)

    def __contains__(self, lexicon_id: object) -> bool:
        return lexicon_id in self._by_id

    def get(self, lexicon_id: str) -> LexiconEntry | None:
        return self._by_id.get(lexicon_id)

    def lookup(self, term: str) -> LexiconEntry | None:
        """The entry with this exact term (after match-key folding), else None."""
        return self._by_key.get(match_key(term))

    def has_variant(self, lexicon_id: str, term: str) -> bool:
        """True when ``term`` is one of the forms of ``lexicon_id``. A correction that fails this is
        rejected."""
        entry = self.lookup(term)
        return entry is not None and entry.id == lexicon_id

    def find_in_text(self, text: str) -> list[LexiconMatch]:
        """Non-overlapping exact mentions in ``text``, longest first, left to right."""
        tokens = tokenize(text)
        out: list[LexiconMatch] = []
        i = 0
        while i < len(tokens):
            for n in range(min(self._max_tokens, len(tokens) - i), 0, -1):
                entry = self._by_key.get(" ".join(t[2] for t in tokens[i : i + n]))
                if entry is not None:
                    start, end = tokens[i][0], tokens[i + n - 1][1]
                    out.append(LexiconMatch(text[start:end], start, end, entry))
                    i += n
                    break
            else:
                i += 1
        return out


def _str_list(raw: object, where: str, problems: list[str]) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        problems.append(f"{where}: must be a list of strings")
        return ()
    return tuple(raw)


def _entry(raw: object, index: int, problems: list[str]) -> LexiconEntry | None:
    if not isinstance(raw, Mapping):
        problems.append(f"entry {index}: not a mapping")
        return None
    missing = [f for f in FIELDS if f not in raw]
    extra = sorted(str(k) for k in raw if k not in FIELDS)
    if missing or extra:
        problems.append(f"entry {index}: missing {missing}, unknown {extra}")
        return None
    eid, en, category = raw["id"], raw["en"], raw["category"]
    where = f"entry {index} ({eid})"
    if not isinstance(eid, str) or not _ID_RE.match(eid):
        problems.append(f"{where}: id must match {_ID_RE.pattern}")
    if not isinstance(en, str) or not _EN_RE.match(en):
        problems.append(f"{where}: en must be lowercase English")
    if category not in CATEGORIES:
        problems.append(f"{where}: unknown category {category!r}")
    hi = _str_list(raw["hi_deva"], f"{where}.hi_deva", problems)
    roman = _str_list(raw["romanized"], f"{where}.romanized", problems)
    vague = _str_list(raw["typical_vague_units"], f"{where}.typical_vague_units", problems)
    if not hi:
        problems.append(f"{where}: hi_deva needs at least one spelling")
    problems.extend(
        f"{where}: hi_deva {t!r} is not Devanagari words" for t in hi if not _DEVA_RE.match(t)
    )
    problems.extend(
        f"{where}: romanized {t!r} must be lowercase a-z words"
        for t in roman
        if not _ROMAN_RE.match(t)
    )
    problems.extend(
        f"{where}: {u!r} is not a contract vague unit" for u in vague if u not in VAGUE_UNITS
    )
    return LexiconEntry(str(eid), str(en), hi, roman, str(category), vague)


def parse_lexicon(data: Any) -> Lexicon:
    """Check a parsed YAML document and build the lexicon. Raises LexiconError listing every
    problem."""
    problems: list[str] = []
    if not isinstance(data, Mapping) or set(data) != {"version", "entries"}:
        raise LexiconError("top level must have exactly: version, entries")
    if not isinstance(data["version"], int) or isinstance(data["version"], bool):
        problems.append("version must be an integer")
    raw_entries = data["entries"]
    if not isinstance(raw_entries, list) or not raw_entries:
        raise LexiconError("entries must be a non-empty list")
    entries = [
        e for i, raw in enumerate(raw_entries) if (e := _entry(raw, i, problems)) is not None
    ]

    seen_ids: set[str] = set()
    owner: dict[str, str] = {}
    for e in entries:
        if e.id in seen_ids:
            problems.append(f"duplicate id {e.id!r}")
        seen_ids.add(e.id)
        for key in {match_key(t) for t in e.terms}:
            if key in owner and owner[key] != e.id:
                problems.append(f"term {key!r} is in both {owner[key]!r} and {e.id!r}")
            owner.setdefault(key, e.id)
    if problems:
        raise LexiconError("; ".join(problems))
    return Lexicon(entries, int(data["version"]))


def load_lexicon(path: Path | str = DEFAULT_PATH) -> Lexicon:
    with open(path, encoding="utf-8") as f:
        return parse_lexicon(yaml.safe_load(f))


@lru_cache(maxsize=1)
def default_lexicon() -> Lexicon:
    """The packaged lexicon, loaded once per process."""
    return load_lexicon(DEFAULT_PATH)
