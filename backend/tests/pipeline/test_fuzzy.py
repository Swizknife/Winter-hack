"""lexicon/fuzzy.py: the rapidfuzz-equal ratio and lexicon candidates (docs/AI_PIPELINE.md §2.5)."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from backend.app.pipeline.lexicon.fuzzy import FuzzyIndex, lcs_length, ratio, similar
from backend.app.pipeline.lexicon.loader import default_lexicon

TRANSCRIPT = (
    Path(__file__).resolve().parents[3]
    / "contracts"
    / "fixtures"
    / "gajar_ka_halwa"
    / "transcript.json"
)
ALPHABET = "abcघीइलायचीपाउडर "


def dp_lcs(a: str, b: str) -> int:
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def random_pairs(n: int) -> list[tuple[str, str]]:
    rnd = random.Random(20261218)  # noqa: S311 - seeded test data, not security
    return [
        (
            "".join(rnd.choice(ALPHABET) for _ in range(rnd.randint(0, 40))),
            "".join(rnd.choice(ALPHABET) for _ in range(rnd.randint(0, 90))),
        )
        for _ in range(n)
    ]


@pytest.fixture(scope="module")
def index() -> FuzzyIndex:
    return FuzzyIndex(default_lexicon())


def utterance(uid: str) -> str:
    text: str = next(
        u["textOriginal"]
        for u in json.loads(TRANSCRIPT.read_text(encoding="utf-8"))["utterances"]
        if u["id"] == uid
    )
    return text


def test_bit_parallel_lcs_equals_dynamic_programming() -> None:
    for a, b in random_pairs(2000):
        assert lcs_length(a, b) == dp_lcs(a, b) == lcs_length(b, a)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("this is a test", "this is a test!", 96.55172413793103),  # rapidfuzz's documented example
        ("", "", 100.0),
        ("abc", "", 0.0),
        ("घी", "घी", 100.0),
        ("इलाइची", "इलायची", 1000 / 12),
    ],
)
def test_ratio_values(a: str, b: str, expected: float) -> None:
    assert ratio(a, b) == pytest.approx(expected)


def test_ratio_equals_rapidfuzz_when_installed() -> None:
    fuzz = pytest.importorskip("rapidfuzz.fuzz")
    for a, b in random_pairs(500):
        assert ratio(a, b) == pytest.approx(fuzz.ratio(a, b))


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("इलाइची", "इलायची", True),  # one letter misheard
        ("प्याज", "प्याज़", True),  # nukta folded by match_key
        ("Ghee", "ghee", True),
        ("से", "सेब", False),  # 2-3 letters: exact only
        ("चीनी", "नमक", False),  # a different ingredient
    ],
)
def test_similar(a: str, b: str, expected: bool) -> None:
    assert similar(a, b) is expected


def test_misheard_cardamom_is_a_candidate(index: FuzzyIndex) -> None:
    [c] = index.candidates(utterance("u-0011"))
    assert (c.lexicon_id, c.term, c.span, c.score) == (
        "cardamom",
        "इलायची पाउडर",
        "इलाइची पाउडर",
        91.7,
    )
    text = utterance("u-0011")
    assert text[c.start : c.end] == c.span


@pytest.mark.parametrize(
    ("uid", "ids"),
    [
        ("u-0002", ["unit_gram", "carrot"]),
        ("u-0004", ["ghee"]),
        ("u-0010", ["sugar"]),
        ("u-0006", []),  # "से" no longer pulls in "सेब" (apple)
    ],
)
def test_fixture_candidates(index: FuzzyIndex, uid: str, ids: list[str]) -> None:
    assert [c.lexicon_id for c in index.candidates(utterance(uid))] == ids


def test_romanized_typos_match(index: FuzzyIndex) -> None:
    found = {c.lexicon_id: c for c in index.candidates("thodi ilaychi daalo aur cheeni")}
    assert found["cardamom"].span == "ilaychi" and found["cardamom"].score == 85.7
    assert found["sugar"].score == 100.0


def test_limit_and_threshold(index: FuzzyIndex) -> None:
    text = "घी चीनी नमक दूध गाजर इलायची"
    assert len(index.candidates(text)) == 6
    assert len(index.candidates(text, limit=2)) == 2
    assert [c.lexicon_id for c in index.candidates("इलाइची", min_ratio=90)] == []
    with pytest.raises(ValueError):
        index.candidates(text, min_ratio=0)
