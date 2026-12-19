"""scripts/build_vocabulary.py: the Transcribe hi-IN custom vocabulary table.
prompts/AGENT_PROMPT_MEMBER_3_AI.md §7.4.

AWS rules checked on 2026-12-18 against
https://docs.aws.amazon.com/transcribe/latest/dg/custom-vocabulary-create-table.html and
https://docs.aws.amazon.com/transcribe/latest/dg/charsets.html#char-hindi .
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from backend.app.pipeline.lexicon.loader import default_lexicon

REPO = Path(__file__).resolve().parents[3]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_vocabulary", REPO / "scripts" / "build_vocabulary.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_vocabulary"] = module
    spec.loader.exec_module(module)
    return module


bv = _load_script()

# The Hindi Phrase character set, typed out separately from the script so that a slip in either
# shows up.
AWS_HINDI = {
    0x002D,
    0x002E,
    0x0901,
    0x0902,
    0x0903,
    0x0905,
    0x0906,
    0x0907,
    0x0908,
    0x0909,
    0x090A,
    0x090B,
    0x090F,
    0x0910,
    0x0911,
    0x0913,
    0x0914,
    0x0915,
    0x0916,
    0x0917,
    0x0918,
    0x0919,
    0x091A,
    0x091B,
    0x091C,
    0x091D,
    0x091E,
    0x091F,
    0x0920,
    0x0921,
    0x0922,
    0x0923,
    0x0924,
    0x0925,
    0x0926,
    0x0927,
    0x0928,
    0x092A,
    0x092B,
    0x092C,
    0x092D,
    0x092E,
    0x092F,
    0x0930,
    0x0932,
    0x0935,
    0x0936,
    0x0937,
    0x0938,
    0x0939,
    0x093E,
    0x093F,
    0x0940,
    0x0941,
    0x0942,
    0x0943,
    0x0945,
    0x0947,
    0x0948,
    0x0949,
    0x094B,
    0x094C,
    0x094D,
    0x095B,
    0x095C,
    0x095D,
}


@pytest.fixture(scope="module")
def table() -> str:
    return str(bv.render(bv.build_rows(default_lexicon())))


def test_script_character_set_matches_aws() -> None:
    assert {ord(c) for c in bv.ALLOWED} == AWS_HINDI


def test_table_format(table: str) -> None:
    raw = table.encode("utf-8")
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    assert len(raw) <= 50_000
    lines = table.splitlines()
    assert lines[0] == "Phrase\tSoundsLike\tIPA\tDisplayAs"
    phrases = []
    for line in lines[1:]:
        phrase, sounds_like, ipa, display = line.split("\t")
        assert sounds_like == "" and ipa == ""  # no longer supported by Transcribe
        assert phrase and len(phrase) <= 256
        assert {ord(c) for c in phrase} <= AWS_HINDI, phrase
        assert phrase[0] not in "-.'" and phrase[-1] not in "-'" and "--" not in phrase
        assert display == (phrase.replace("-", " ") if "-" in phrase else "")
        phrases.append(phrase)
    assert len(phrases) == len(set(phrases))
    assert len(phrases) >= 150


def test_every_devanagari_term_is_in_the_table(table: str) -> None:
    phrases = {line.split("\t")[0] for line in table.splitlines()[1:]}
    for entry in default_lexicon().entries:
        for term in entry.hi_deva:
            assert bv.phrase_row(term)[0] in phrases, (entry.id, term)


def test_build_is_deterministic(table: str) -> None:
    assert bv.render(bv.build_rows(default_lexicon())) == table


@pytest.mark.parametrize(
    ("term", "phrase", "display"),
    [
        ("घी", "घी", ""),
        ("हरी मिर्च", "हरी-मिर्च", "हरी मिर्च"),
        ("गु\u0921\u093c", "गु\u095c", ""),  # ड + nukta → precomposed ड़
        ("गु\u095c", "गु\u095c", ""),  # already precomposed
        ("कढ़ी पत्ता", "क\u095dी-पत्ता", "क\u095dी पत्ता"),  # ढ़
        ("ज़ीरा", "\u095bीरा", ""),  # ज़
        ("\u0958ीमा", "कीमा", ""),  # क़ is mapped to क, as Transcribe does
        ("कॉफ़ी", "कॉफी", ""),  # फ़ → फ
        ("हरी\u200dमिर्च", "हरीमिर्च", ""),  # zero-width joiner dropped
    ],
)
def test_phrase_conversion(term: str, phrase: str, display: str) -> None:
    assert bv.phrase_row(term) == (phrase, display)
    assert "\u093c" not in phrase


@pytest.mark.parametrize(
    "term",
    [
        "ghee",
        "घी 2",
        "घी।",
        "दाल\u0933",
        "\u0938\u093cाल",
        "॰घी",  # outside the character set
        "-घी",
        "घी-",
        "घी--तेल",
        "घी.",
        "घी" * 130,  # Phrase rules: hyphens, periods, length
    ],
)
def test_terms_outside_the_hindi_set_are_rejected(term: str) -> None:
    with pytest.raises(bv.VocabularyError):
        bv.phrase_row(term)


def test_oversized_vocabulary_is_rejected() -> None:
    with pytest.raises(bv.VocabularyError, match="limit"):
        bv.render([("घी" * 100, "")] * 200)


def test_cli_check_and_out(tmp_path: Path, table: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert bv.main(["--check"]) == 0
    out = tmp_path / "vocab" / "andaaz-cooking-hi.txt"
    assert bv.main(["--out", str(out)]) == 0
    assert out.read_bytes() == table.encode("utf-8")
    assert "phrases" in capsys.readouterr().err


def test_cli_reports_a_bad_lexicon(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "version: 1\nentries:\n  - {id: test_item, en: test item, hi_deva: [घी\u0933], "
        "romanized: [],"
        " category: dairy, typical_vague_units: []}\n",
        encoding="utf-8",
    )
    assert bv.main(["--lexicon", str(bad), "--check"]) == 1
    err = capsys.readouterr().err
    assert (
        "test_item" in err and "U+0933" in err
    )  # the lexicon itself is valid; ळ has no hi-IN form
