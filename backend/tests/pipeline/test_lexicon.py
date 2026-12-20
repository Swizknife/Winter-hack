"""lexicon/ingredients.yaml + loader.py. Handoff M3.4, docs/MODEL_STRATEGY.md §5 row 1."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from backend.app.pipeline.lexicon.loader import (
    DEFAULT_PATH,
    VAGUE_UNITS,
    LexiconError,
    default_lexicon,
    load_lexicon,
    match_key,
    parse_lexicon,
)

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "contracts" / "fixtures"
LABELS = REPO / "backend" / "eval" / "labels"


def _walk(node: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_lexicon_has_about_300_entries() -> None:
    assert len(load_lexicon()) >= 300  # docs/MODEL_STRATEGY.md §4 row 1


# Said in nearly every video, and no food. As a lexicon term, one of them would be read as an
# ingredient each time, and the custom vocabulary would pull the recognizer towards it.
EVERYDAY = """
आज हम पहले अब फिर इसके बाद थोड़ा सा डालो डालेंगे मिलाओ अच्छे से पकने दो पकाओ भूनना भूनो गरम ठंडा
बारीक मोटा मोटी छोटा छोटी बड़ा बड़ी बड़े सफेद काला काली हरा हरी लाल पीला सुनहरा रंग खुशबू स्वाद
देखो मिनट घंटा आधा डेढ़ ढाई कड़ाही पतीला कुकर ढक्कन ढक गैस आंच धीमी चलाते रहो जब तक सूख जाए
उबाल पीस मसाला मसाले सब्जी सब्ज़ी रोटी पराठा हलवा खीर सलाद खाना घर दादी दोस्तों चैनल जरूर बहुत
तैयार प्लेट मटका छलनी फ्रिज रात भर भिगो साफ निकाल अलग तलना कुछ नहीं अगर जो वाला सैलरी समान सेम
aaj hum pehle phir thoda daalo milao bhuno garam barik chhota bada kala hara lal dekho matki kadhai
dhakkan cooker gas ubaal sabzi sabji roti kheer halwa khana ghar dadi zaroor bahut taiyar raat agar
"""


def test_no_everyday_word_is_a_term() -> None:
    assert [w for w in EVERYDAY.split() if default_lexicon().lookup(w) is not None] == []


@pytest.mark.parametrize(
    ("said", "food"),
    [
        ("आलू बुखारा डालो", "plum"),  # not a potato
        ("कबाब चीनी", "cubeb"),  # not sugar
        ("नारियल का दूध डालो", "coconut_milk"),  # neither coconut nor milk
        ("नारियल पानी", "coconut_water"),
        ("इमली का पानी", "tamarind_pulp"),
        ("शाही जीरा", "caraway_seeds"),
        ("हरा चना", "green_chickpeas"),
        ("सिंघाड़े का आटा", "water_chestnut_flour"),
    ],
)
def test_a_name_made_of_other_foods_is_one_food(said: str, food: str) -> None:
    assert [m.entry.id for m in default_lexicon().find_in_text(said)] == [food]


def test_every_lexicon_id_used_in_fixtures_and_labels_exists() -> None:
    lx = default_lexicon()
    used: set[str] = set()
    for path in FIXTURES.rglob("*.json"):
        for key, value in _walk(json.loads(path.read_text(encoding="utf-8"))):
            if key in {"lexiconId", "lexicon_id", "object_lexicon_id"} and value is not None:
                used.add(value)
    for path in LABELS.glob("*.yaml"):
        if path.name == "_schema.yaml":
            continue
        for key, value in _walk(yaml.safe_load(path.read_text(encoding="utf-8"))):
            if key == "lexiconId":
                used.add(value)
            elif key == "target" and not value.startswith("s"):
                used.add(value.split(".")[0])
    assert {"carrot", "ghee", "milk", "sugar", "cardamom"} <= used
    assert sorted(u for u in used if u not in lx) == []


def test_fixture_correction_targets_are_lexicon_variants() -> None:
    """The fixture's speech correction (इलाइची → इलायची) maps to cardamom, as the post-check
    requires."""
    lx = default_lexicon()
    bundle = json.loads(
        (FIXTURES / "gajar_ka_halwa" / "evidence_bundle.json").read_text(encoding="utf-8")
    )
    corrected = [u for u in bundle["transcript"]["utterances"] if u["textCorrected"]]
    assert corrected
    for u in corrected:
        changed = [
            b
            for a, b in zip(u["textOriginal"].split(), u["textCorrected"].split(), strict=True)
            if a != b
        ]
        assert changed
        for word in changed:
            entry = lx.lookup(word)
            assert entry is not None, word
            assert lx.has_variant(entry.id, word)
    assert lx.has_variant("cardamom", "इलायची")


@pytest.mark.parametrize(
    ("lexicon_id", "term", "ok"),
    [
        ("cardamom", "इलायची", True),
        ("cardamom", "elaichi", True),
        ("cardamom", "green cardamom", True),
        ("ghee", "इलायची", False),  # a variant of another entry
        ("cardamom", "इलाइची", False),  # a misheard form is not a variant
        ("no_such_id", "घी", False),
    ],
)
def test_has_variant(lexicon_id: str, term: str, ok: bool) -> None:
    assert default_lexicon().has_variant(lexicon_id, term) is ok


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("प्याज", "प्याज़"),  # nukta
        ("प्याज़", "प्या\u095b"),  # precomposed ज़ (U+095B) vs ज + nukta
        ("गुड़", "गु\u095c"),  # decomposed vs precomposed ड़
        ("पाँच", "पांच"),  # chandrabindu vs anusvara
        ("Haldi", "haldi"),
        ("हरी  मिर्च", "हरी मिर्च"),
        ("हरी\u200dमिर्च", "हरीमिर्च"),
    ],
)
def test_match_key_folds_spelling_variants(a: str, b: str) -> None:
    assert match_key(a) == match_key(b)


def test_lookup_uses_the_match_key() -> None:
    lx = default_lexicon()
    assert lx.lookup("प्याज") is lx.lookup("प्याज़") is lx.get("onion")
    assert lx.lookup("HALDI") is lx.get("turmeric")
    assert lx.lookup("मिर्च") is None  # ambiguous bare word left out on purpose


def test_find_in_text_prefers_longest_match_and_returns_exact_spans() -> None:
    text = "एक कटोरी पत्ता गोभी, हरी मिर्च और थोड़ा सा सरसों का तेल; फिर सरसों।"
    found = default_lexicon().find_in_text(text)
    assert [(m.span, m.entry.id) for m in found] == [
        ("कटोरी", "unit_katori"),
        ("पत्ता गोभी", "cabbage"),
        ("हरी मिर्च", "green_chili"),
        ("सरसों का तेल", "mustard_oil"),
        ("सरसों", "mustard_seeds"),
    ]
    assert all(text[m.start : m.end] == m.span for m in found)


def test_find_in_text_reads_hinglish() -> None:
    found = default_lexicon().find_in_text("pehle 500 gram gajar lo aur thoda ghee")
    assert [m.entry.id for m in found] == ["unit_gram", "carrot", "ghee"]


def test_fixture_utterance_mentions() -> None:
    """The ingredient mentions frames_dense samples around (AI_PIPELINE §2.4)."""
    t = json.loads((FIXTURES / "gajar_ka_halwa" / "transcript.json").read_text(encoding="utf-8"))
    lx = default_lexicon()
    found = {
        u["id"]: [m.entry.id for m in lx.find_in_text(u["textOriginal"])] for u in t["utterances"]
    }
    assert found["u-0002"] == ["unit_gram", "carrot"]
    assert found["u-0004"] == ["ghee"]
    assert found["u-0010"] == ["sugar"]
    assert found["u-0011"] == []  # misheard "इलाइची": fuzzy matching in speech_normalize, not here


def test_every_entry_is_well_formed() -> None:
    for e in default_lexicon().entries:
        assert e.hi_deva and set(e.typical_vague_units) <= VAGUE_UNITS
        assert e.category != "unit" or e.id.startswith("unit_")


def test_default_lexicon_is_cached() -> None:
    assert default_lexicon() is default_lexicon()


# --- validation ----------------------------------------------------------------------------------


def _doc() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(DEFAULT_PATH.read_text(encoding="utf-8"))
    return {"version": raw["version"], "entries": copy.deepcopy(raw["entries"][:3])}


def _with(change: dict[str, Any], index: int = 0) -> dict[str, Any]:
    doc = _doc()
    doc["entries"][index].update(change)
    return doc


@pytest.mark.parametrize(
    ("doc", "message"),
    [
        (_with({"id": "Carrot"}), "id must match"),
        (_with({"id": "onion"}), "duplicate id"),
        (_with({"category": "veg"}), "unknown category"),
        (_with({"typical_vague_units": ["tbsp"]}), "not a contract vague unit"),
        (_with({"hi_deva": ["gajar"]}), "not Devanagari"),
        (_with({"hi_deva": ["गाजर।"]}), "not Devanagari"),
        (_with({"hi_deva": []}), "at least one spelling"),
        (_with({"romanized": ["Gajar"]}), "lowercase a-z"),
        (_with({"romanized": [True]}), "list of strings"),
        (_with({"hi_deva": ["प्याज"]}), "is in both"),
        (_with({"romanized": ["onion"]}), "is in both"),
        (_with({"en": "Carrot!"}), "lowercase English"),
        (_with({"colour": "orange"}), "unknown ['colour']"),
    ],
)
def test_invalid_lexicons_are_rejected(doc: dict[str, Any], message: str) -> None:
    with pytest.raises(LexiconError, match=re.escape(message)):
        parse_lexicon(doc)


def test_entry_missing_a_field_is_rejected() -> None:
    doc = _doc()
    del doc["entries"][1]["category"]
    with pytest.raises(LexiconError, match=re.escape("missing ['category']")):
        parse_lexicon(doc)


@pytest.mark.parametrize(
    "doc", [[], {"entries": []}, {"version": 1, "entries": []}, {"version": 1}]
)
def test_bad_top_level_is_rejected(doc: Any) -> None:
    with pytest.raises(LexiconError):
        parse_lexicon(doc)


def test_all_problems_are_reported_together() -> None:
    doc = _with({"category": "veg", "typical_vague_units": ["tbsp"]})
    with pytest.raises(LexiconError) as info:
        parse_lexicon(doc)
    assert "unknown category" in str(info.value) and "not a contract vague unit" in str(info.value)
