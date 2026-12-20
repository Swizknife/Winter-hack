"""speech/parse.py: Transcribe JSON → utterances. docs/AI_PIPELINE.md §2.2, handoff M3.4 tests."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from backend.app.pipeline.speech.parse import (
    TranscribeOutputError,
    build_transcript,
    extract_words,
    group_utterances,
)

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"


def pron(
    w: str, start: float, end: float, conf: float | None = 0.9, lang: str | None = None
) -> dict[str, Any]:
    alt: dict[str, Any] = {"content": w}
    if conf is not None:
        alt["confidence"] = str(conf)
    item: dict[str, Any] = {
        "type": "pronunciation",
        "start_time": str(start),
        "end_time": str(end),
        "alternatives": [alt],
    }
    if lang is not None:
        item["language_code"] = lang
    return item


def punct(p: str) -> dict[str, Any]:
    return {"type": "punctuation", "alternatives": [{"content": p, "confidence": "0.0"}]}


def raw(*items: dict[str, Any], language_code: str | None = None) -> dict[str, Any]:
    results: dict[str, Any] = {"transcripts": [{"transcript": ""}], "items": list(items)}
    if language_code:
        results["language_code"] = language_code
    return {"jobName": "andaaz-test-a1", "results": results, "status": "COMPLETED"}


def texts(r: dict[str, Any]) -> list[str]:
    return [u["textOriginal"] for u in build_transcript(r, job_id=JOB)["utterances"]]


# --- the golden fixture --------------------------------------------------------------------------


def test_fixture_raw_parses_to_fixture_transcript() -> None:
    raw_json = json.loads((FIXTURES / "transcribe_raw.json").read_text(encoding="utf-8"))
    expected = json.loads((FIXTURES / "transcript.json").read_text(encoding="utf-8"))
    assert build_transcript(raw_json, job_id=expected["jobId"], source="fixture") == expected


# --- utterance grouping --------------------------------------------------------------------------


@pytest.mark.parametrize(("gap", "utterances"), [(0.59, 1), (0.6, 2), (0.61, 2), (2.0, 2)])
def test_pause_of_at_least_0_6_s_splits(gap: float, utterances: int) -> None:
    r = raw(pron("घी", 1.0, 1.5), pron("डालो", round(1.5 + gap, 3), round(2.0 + gap, 3)))
    assert len(texts(r)) == utterances


@pytest.mark.parametrize("mark", ["।", ".", "?", "!"])
def test_sentence_final_punctuation_splits_without_a_pause(mark: str) -> None:
    r = raw(pron("बनाएंगे", 1.0, 1.5), punct(mark), pron("पहले", 1.6, 2.0))
    assert texts(r) == [f"बनाएंगे{mark}", "पहले"]


def test_comma_does_not_split() -> None:
    r = raw(pron("गाजर", 1.0, 1.5), punct(","), pron("घी", 1.6, 2.0))
    assert texts(r) == ["गाजर, घी"]


def test_utterance_is_capped_at_12_s() -> None:
    # Words every 0.5 s with 0.1 s gaps: no pause, no punctuation.
    items = [pron(f"w{i}", i * 0.5, i * 0.5 + 0.4) for i in range(40)]  # 0.0 … 19.9 s
    t = build_transcript(raw(*items), job_id=JOB)
    for u in t["utterances"]:
        assert u["endS"] - u["startS"] <= 12.0
    assert len(t["utterances"]) == 2
    assert t["utterances"][0]["endS"] == 11.9  # w23 ends at 11.9; w24 would end at 12.4
    assert t["utterances"][1]["startS"] == 12.0


def test_exactly_12_s_does_not_split() -> None:
    r = raw(pron("a", 0.0, 6.0), pron("b", 6.1, 12.0))
    assert len(texts(r)) == 1


def test_ids_are_sequential_in_time_order() -> None:
    r = raw(pron("एक", 0.0, 0.5), pron("दो", 2.0, 2.5), pron("तीन", 4.0, 4.5))
    ids = [u["id"] for u in build_transcript(r, job_id=JOB)["utterances"]]
    assert ids == ["u-0001", "u-0002", "u-0003"]


def test_empty_result_gives_no_utterances() -> None:
    t = build_transcript(raw(), job_id=JOB)
    assert t == {"jobId": JOB, "utterances": [], "source": "amazon-transcribe"}


# --- punctuation offsets -------------------------------------------------------------------------


def test_punctuation_attaches_to_previous_word_with_its_times() -> None:
    words = extract_words(raw(pron("तैयार", 3.2, 3.71), pron("है", 3.75, 4.1), punct("।")))
    assert [(w.text, w.start_s, w.end_s) for w in words] == [("तैयार", 3.2, 3.71), ("है।", 3.75, 4.1)]


def test_no_word_or_offset_is_invented_for_punctuation() -> None:
    r = raw(pron("घी", 1.0, 1.5), punct(","), punct("।"), pron("डालो", 1.6, 2.0))
    t = build_transcript(r, job_id=JOB)
    words = [w for u in t["utterances"] for w in u["words"]]
    assert [(w["w"], w["startS"], w["endS"]) for w in words] == [
        ("घी,।", 1.0, 1.5),
        ("डालो", 1.6, 2.0),
    ]


def test_leading_punctuation_is_dropped() -> None:
    assert [w.text for w in extract_words(raw(punct("."), pron("अब", 0.5, 0.9)))] == ["अब"]


# --- low confidence and language codes ----------------------------------------------------------


def test_low_confidence_words_are_flagged_below_0_6() -> None:
    r = raw(
        pron("थोड़ी", 0.0, 0.5, 0.96),
        pron("इलाइची", 0.55, 1.0, 0.52),
        pron("पाउडर", 1.05, 1.5, 0.6),
        pron("डालो", 1.55, 2.0, None),
    )
    u = build_transcript(r, job_id=JOB)["utterances"][0]
    assert u["lowConfidenceSpans"] == ["इलाइची"]
    assert u["words"][3]["confidence"] is None
    assert u["confidence"] == round(
        (0.96 + 0.52 + 0.6) / 3, 3
    )  # words without confidence are left out


def test_language_codes_are_collected_in_order() -> None:
    r = raw(
        pron("पहले", 0.0, 0.4, lang="hi-IN"),
        pron("grate", 0.5, 0.9, lang="en-IN"),
        pron("करो", 1.0, 1.3, lang="hi-IN"),
    )
    assert build_transcript(r, job_id=JOB)["utterances"][0]["languageCodes"] == ["hi-IN", "en-IN"]


def test_single_language_job_uses_the_result_language() -> None:
    r = raw(pron("hello", 0.0, 0.4), language_code="en-IN")
    assert build_transcript(r, job_id=JOB)["utterances"][0]["languageCodes"] == ["en-IN"]


# --- text_original is the Transcribe text, byte for byte ----------------------------------------


def test_text_original_is_not_normalized() -> None:
    word = "थो\u095cा"  # precomposed ड़; any Unicode normalization would split it
    assert unicodedata.normalize("NFC", word) != word
    u = build_transcript(raw(pron(word, 0.0, 0.5), pron("सा", 0.55, 0.8)), job_id=JOB)[
        "utterances"
    ][0]
    assert u["textOriginal"].encode() == f"{word} सा".encode()
    assert u["textCorrected"] is None and u["translationEn"] is None


# --- malformed output ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"results": {"items": [{"type": "pronunciation", "alternatives": [{"content": "x"}]}]}},
        {"results": {"items": [pron("x", 2.0, 1.0)]}},
        {"results": {"items": [pron("x", -1.0, 1.0)]}},
        {"results": {"items": [pron("x", 0.0, 1.0, conf=1.5)]}},
        {"results": {"items": [{"type": "speaker_change", "alternatives": [{"content": "x"}]}]}},
        {
            "results": {
                "items": [
                    {
                        "type": "pronunciation",
                        "start_time": "0",
                        "end_time": "1",
                        "alternatives": [],
                    }
                ]
            }
        },
    ],
)
def test_malformed_output_is_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(TranscribeOutputError):
        build_transcript(bad, job_id=JOB)


def test_grouping_is_deterministic() -> None:
    items = [pron(f"w{i}", i * 0.7, i * 0.7 + 0.3) for i in range(30)]
    words = extract_words(raw(*items))
    assert group_utterances(words) == group_utterances(list(words))
