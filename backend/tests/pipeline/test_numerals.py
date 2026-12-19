"""speech/numerals.py: table-driven Hindi / Hinglish numeral and unit tests. docs/AI_PIPELINE.md §5,
handoff M3.4."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.app.pipeline.speech.numerals import find_quantities, parse_number

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"

# Copied from INTEGRATION_CONTRACT.md §3 (StandardUnit, vague units).
STANDARD_UNITS = {"g", "kg", "ml", "l", "tsp", "tbsp", "cup", "piece"}
VAGUE_UNITS = {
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
TIME_UNITS = {"minute", "second", "hour"}

# (text, [(span, amount, amount_max, unit)])
CASES: list[tuple[str, list[tuple[str, float | None, float | None, str | None]]]] = [
    # number words (romanized and Devanagari) with units
    ("ek chammach ghee", [("ek chammach", 1, None, "spoonful")]),
    ("do katori chawal", [("do katori", 2, None, "katori")]),
    ("teen cup paani", [("teen cup", 3, None, "cup_unspecified")]),
    ("char glass doodh", [("char glass", 4, None, "glass")]),
    ("paanch minute", [("paanch minute", 5, None, "minute")]),
    ("दो कटोरी चावल", [("दो कटोरी", 2, None, "katori")]),
    ("पांच मिनट तक भूनो", [("पांच मिनट", 5, None, "minute")]),
    # fractions and prefixes
    ("dhai sau gram cheeni", [("dhai sau gram", 250, None, "g")]),
    ("dhai cup doodh", [("dhai cup", 2.5, None, "cup_unspecified")]),
    ("dedh kilo gajar", [("dedh kilo", 1.5, None, "kg")]),
    ("डेढ़ कप दूध", [("डेढ़ कप", 1.5, None, "cup_unspecified")]),
    ("aadha chammach namak", [("aadha chammach", 0.5, None, "spoonful")]),
    ("आधा लीटर दूध", [("आधा लीटर", 0.5, None, "l")]),
    ("sawa kilo gajar", [("sawa kilo", 1.25, None, "kg")]),
    ("sawa do cup", [("sawa do cup", 2.25, None, "cup_unspecified")]),
    ("paune do kilo", [("paune do kilo", 1.75, None, "kg")]),
    ("saadhe teen sau gram", [("saadhe teen sau gram", 350, None, "g")]),
    ("paav kilo paneer", [("paav kilo", 0.25, None, "kg")]),
    ("ek paav doodh", [("ek paav", 0.25, None, None)]),
    # digits
    ("250 gram paneer", [("250 gram", 250, None, "g")]),
    ("पहले 500 gram गाजर लो", [("500 gram", 500, None, "g")]),
    ("250gm paneer", [("250gm", 250, None, "g")]),
    ("१ लीटर दूध", [("१ लीटर", 1, None, "l")]),
    ("२५० ग्राम खोया", [("२५० ग्राम", 250, None, "g")]),
    ("1/2 tsp jeera", [("1/2 tsp", 0.5, None, "tsp")]),
    ("1.5 litre doodh", [("1.5 litre", 1.5, None, "l")]),
    ("½ cup sugar", [("½ cup", 0.5, None, "cup_unspecified")]),
    ("1,000 ml paani", [("1,000 ml", 1000, None, "ml")]),
    ("2 kg", [("2 kg", 2, None, "kg")]),
    # explicit measuring units stay standard; household ones stay vague
    ("ek tablespoon ghee", [("ek tablespoon", 1, None, "tbsp")]),
    ("ek tea spoon haldi", [("ek tea spoon", 1, None, "tsp")]),
    ("ek measuring cup maida", [("ek measuring cup", 1, None, "cup")]),
    ("ek bada chammach", [("ek bada chammach", 1, None, "spoonful")]),
    ("ek chai ka chammach", [("ek chai ka chammach", 1, None, "spoonful")]),
    ("ek chutki haldi", [("ek chutki", 1, None, "pinch")]),
    ("ek kadchi daal", [("ek kadchi", 1, None, "ladle")]),
    ("mutthi bhar kaju", [("mutthi bhar", None, None, "handful")]),
    ("do mutthi poha", [("do mutthi", 2, None, "handful")]),
    # descriptors
    ("थोड़ा सा घी डाल दो", [("थोड़ा सा", None, None, "thoda_sa")]),
    ("thoda sa ghee", [("thoda sa", None, None, "thoda_sa")]),
    ("थोड़ी इलाइची पाउडर डालो", [("थोड़ी", None, None, "thoda_sa")]),
    ("andaaz se namak", [("andaaz se", None, None, "as_needed")]),
    ("स्वाद अनुसार नमक", [("स्वाद अनुसार", None, None, "as_needed")]),
    # ranges
    ("do-teen chammach ghee", [("do-teen chammach", 2, 3, "spoonful")]),
    ("do teen chammach", [("do teen chammach", 2, 3, "spoonful")]),
    ("2 se 3 minute", [("2 se 3 minute", 2, 3, "minute")]),
    ("das-bees minute", [("das-bees minute", 10, 20, "minute")]),
    ("do-teen sau gram", [("do-teen sau gram", 200, 300, "g")]),
    # time
    ("दस minute तक चलाते रहो", [("दस minute", 10, None, "minute")]),
    ("aadha ghanta", [("aadha ghanta", 0.5, None, "hour")]),
    ("30 second", [("30 second", 30, None, "second")]),
    # bare counts
    ("do pyaaz kaat lo", [("do", 2, None, None)]),
    ("teen tamatar", [("teen", 3, None, None)]),
    # several mentions
    (
        "500 gram gajar aur ek katori doodh",
        [("500 gram", 500, None, "g"), ("ek katori", 1, None, "katori")],
    ),
    # not quantities
    ("अब चीनी डालो", []),
    ("daal do", []),
    ("डाल दो", []),
    ("होने दो फिर", []),
    ("gas band kar do aur", []),
    ("ek baar", []),
    ("pav bhaji", []),
    ("chai ka chammach", []),
    ("do", []),
    ("grate kar lo", []),
]


@pytest.mark.parametrize(("text", "expected"), CASES, ids=[c[0] for c in CASES])
def test_numeral_table(
    text: str, expected: list[tuple[str, float | None, float | None, str | None]]
) -> None:
    got = [(m.span, m.amount, m.amount_max, m.unit) for m in find_quantities(text)]
    assert got == expected


@pytest.mark.parametrize("text", [c[0] for c in CASES])
def test_spans_are_exact_substrings_and_units_are_known(text: str) -> None:
    for m in find_quantities(text):
        assert text[m.start : m.end] == m.span
        assert m.amount is None or isinstance(m.amount, float)
        assert m.amount_max is None or (m.amount is not None and m.amount_max > m.amount)
        if m.unit is None:
            assert m.unit_kind is None and m.amount is not None
        elif m.unit_kind == "standard":
            assert m.unit in STANDARD_UNITS and m.kind == "quantity"
        elif m.unit_kind == "vague":
            assert m.unit in VAGUE_UNITS and m.kind == "quantity"
        else:
            assert m.unit in TIME_UNITS and m.kind == "time"


@pytest.mark.parametrize(
    "word", ["chammach", "चम्मच", "cup", "कप", "katori", "glass", "chutki", "mutthi", "spoon"]
)
def test_household_units_are_never_standard(word: str) -> None:
    (m,) = find_quantities(f"ek {word}")
    assert m.unit_kind == "vague"


@pytest.mark.parametrize(
    ("phrase", "value"),
    [
        ("ek", 1),
        ("do", 2),
        ("teen", 3),
        ("char", 4),
        ("paanch", 5),
        ("das", 10),
        ("bees", 20),
        ("dhai", 2.5),
        ("ढाई", 2.5),
        ("dedh", 1.5),
        ("डेढ़", 1.5),
        ("aadha", 0.5),
        ("आधा", 0.5),
        ("sawa", 1.25),
        ("सवा", 1.25),
        ("paune", 0.75),
        ("paav", 0.25),
        ("पाव", 0.25),
        ("sawa do", 2.25),
        ("paune teen", 2.75),
        ("saadhe chaar", 4.5),
        ("साढ़े तीन", 3.5),
        ("dhai sau", 250),
        ("dedh hazaar", 1500),
        ("paune sau", 75),
        ("teen sau", 300),
        ("250", 250),
        ("२५०", 250),
        ("2.5", 2.5),
        ("1/4", 0.25),
        ("½", 0.5),
    ],
)
def test_parse_number(phrase: str, value: float) -> None:
    assert parse_number(phrase) == value


@pytest.mark.parametrize(
    "phrase", ["", "gram", "do teen", "5 gram", "250gm", "saadhe", "thoda", "1/0", "0"]
)
def test_parse_number_rejects_non_numbers(phrase: str) -> None:
    assert parse_number(phrase) is None


def test_fixture_observed_quantities_are_spoken() -> None:
    """INTEGRATION_CONTRACT §5.4: an observed amount must appear in a cited speech evidence
    (rule-based parser)."""
    bundle = json.loads((FIXTURES / "evidence_bundle.json").read_text(encoding="utf-8"))
    recipe = json.loads((FIXTURES / "recipe_v1.json").read_text(encoding="utf-8"))
    evidence = {e["id"]: e for e in bundle["evidence"]}
    observed = [i for i in recipe["ingredients"] if i["quantity"]["status"] == "observed"]
    assert observed
    for ing in observed:
        q = ing["quantity"]
        spoken = [
            find_quantities(evidence[e]["textOriginal"])
            for e in q["evidenceIds"]
            if evidence[e]["kind"] == "speech"
        ]
        assert any(m.amount == q["amount"] and m.unit == q["unit"] for ms in spoken for m in ms), (
            ing["id"]
        )


def test_fixture_utterances_with_mentions() -> None:
    """The mentions frames_dense uses to choose sampling windows (AI_PIPELINE §2.4)."""
    transcript = json.loads((FIXTURES / "transcript.json").read_text(encoding="utf-8"))
    with_mentions = {
        u["id"] for u in transcript["utterances"] if find_quantities(u["textOriginal"])
    }
    assert with_mentions == {"u-0002", "u-0004", "u-0007", "u-0011"}
