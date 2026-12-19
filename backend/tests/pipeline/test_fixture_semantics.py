"""Semantic checks on the golden fixtures (HANDOFF_MEMBER_3_AI.md M3.1, INTEGRATION_CONTRACT.md
§10).

Schema validation against the Pydantic models is M2's test_fixtures_valid.py. This file checks the
story the fixtures tell, using plain JSON so it runs before the contract package exists.
"""

import itertools
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "contracts" / "fixtures" / "gajar_ka_halwa"
STANDARD_UNITS = {"g", "kg", "ml", "l", "tsp", "tbsp", "cup", "piece"}
MAX_FRAMES_PER_CALL = 8


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def bundle():
    return load("evidence_bundle.json")


@pytest.fixture(scope="module")
def v1():
    return load("recipe_v1.json")


@pytest.fixture(scope="module")
def v2():
    return load("recipe_v2.json")


def by_id(items):
    return {x["id"]: x for x in items}


def cited_evidence(recipe):
    ids = []
    for i in recipe["ingredients"]:
        ids += i["evidenceIds"] + i["quantity"]["evidenceIds"]
    for s in recipe["steps"]:
        ids += s["evidenceIds"]
        for c in s["visualCheckpoints"]:
            ids += c["evidenceIds"]
    for c in recipe["clarifications"]:
        ids += c["evidenceIds"]
        for o in c["options"]:
            if o["quantity"]:
                ids += o["quantity"]["evidenceIds"]
    return ids


def all_quantities(recipe):
    yield from (i["quantity"] for i in recipe["ingredients"])
    for c in recipe["clarifications"]:
        yield from (o["quantity"] for o in c["options"] if o["quantity"])


def ingredient(recipe, lexicon_id):
    return next(i for i in recipe["ingredients"] if i["lexiconId"] == lexicon_id)


@pytest.mark.parametrize("name", ["recipe_v1.json", "recipe_v2.json"])
def test_every_cited_evidence_id_exists(bundle, name):
    known = {e["id"] for e in bundle["evidence"]}
    assert set(cited_evidence(load(name))) - known == set()


def test_evidence_references_resolve(bundle):
    utt = by_id(bundle["transcript"]["utterances"])
    frames = {f["id"] for f in bundle["frames"]}
    obs = by_id(bundle["observations"])
    for e in bundle["evidence"]:
        if e["kind"] == "speech":
            assert e["textOriginal"] == utt[e["utteranceId"]]["textOriginal"], e["id"]
        elif e["kind"] == "frame":
            assert e["frameId"] in frames, e["id"]
        else:
            assert e["observation"] == obs[e["observationId"]]["description"], e["id"]


def test_ghee_is_estimated_with_open_blocking_clarification(bundle, v1):
    ghee = ingredient(v1, "ghee")
    q = ghee["quantity"]
    assert (
        q["status"] == "estimated"
        and q["unit"] is None
        and q["vagueUnit"] == "spoonful"
        and q["amount"] == 1
    )
    c01 = by_id(v1["clarifications"])["c-01"]
    assert c01["status"] == "open" and c01["blocking"] and c01["answer"] is None
    assert c01["target"] == {"type": "ingredient", "id": ghee["id"], "field": "quantity"}
    assert c01["allowKeepApproximate"] and c01["allowCustom"]
    assert {o["label"] for o in c01["options"]} == {"Teaspoon", "Tablespoon"}
    assert c01["question"].startswith("At 00:18,")
    assert v1["validation"]["status"] == "needs_review"


def test_ghee_utterance_and_spoon_frame(bundle):
    u = next(
        u for u in bundle["transcript"]["utterances"] if u["textOriginal"] == "थोड़ा सा घी डाल दो"
    )
    assert (u["startS"], u["endS"]) == (18.2, 19.6)
    assert "f-018500" in {f["id"] for f in bundle["frames"]}
    spoon = [
        o for o in bundle["observations"] if "f-018500" in o["frameIds"] and o["kind"] == "utensil"
    ]
    assert spoon and spoon[0]["label"] == "spoon"


def test_milk_is_visual_only(bundle, v1):
    milk_obs = next(o for o in bundle["observations"] if o["lexiconId"] == "milk")
    assert milk_obs["startS"] <= 71.0 <= milk_obs["endS"]
    overlapping = [
        u["id"]
        for u in bundle["transcript"]["utterances"]
        if u["startS"] < milk_obs["endS"] and u["endS"] > milk_obs["startS"]
    ]
    assert overlapping == [], "an utterance overlaps the milk pour"
    milk = ingredient(v1, "milk")
    assert milk["provenance"] == "visual" and milk["quantity"]["status"] == "unknown"
    steps = [s for s in v1["steps"] if milk["id"] in s["ingredientIds"]]
    assert steps and all(
        s["provenance"] == "visual" and s["sourceUtteranceIds"] == [] for s in steps
    )
    assert all(s["instructionOriginal"] is None for s in steps)


def test_carrots_observed_from_a_spoken_number(bundle, v1):
    q = ingredient(v1, "carrot")["quantity"]
    assert (q["amount"], q["unit"], q["status"]) == (500, "g", "observed")
    ev = by_id(bundle["evidence"])
    assert any(
        ev[e]["kind"] == "speech" and "500" in ev[e]["textOriginal"] for e in q["evidenceIds"]
    )


def test_sugar_unknown(v1):
    q = ingredient(v1, "sugar")["quantity"]
    assert q["status"] == "unknown" and q["amount"] is None and q["unit"] is None


@pytest.mark.parametrize("name", ["recipe_v1.json", "recipe_v2.json"])
def test_no_estimated_quantity_uses_a_standard_unit(name):
    for q in all_quantities(load(name)):
        if q["status"] == "estimated":
            assert q["unit"] is None
        if q["unit"] in STANDARD_UNITS:
            assert q["status"] in {"observed", "confirmed"}


def test_v2_applies_the_tablespoon_answer(v1, v2):
    answers = load("answers_c01_tbsp.json")
    assert answers["expectedVersion"] == v1["version"] == 1
    (item,) = answers["answers"]
    c01_v1 = by_id(v1["clarifications"])["c-01"]
    chosen = next(o for o in c01_v1["options"] if o["id"] == item["optionId"])
    assert (item["clarificationId"], item["choice"], chosen["label"]) == (
        "c-01",
        "option",
        "Tablespoon",
    )
    ghee = ingredient(v2, "ghee")
    assert ghee["quantity"] == chosen["quantity"]
    assert ghee["quantity"]["status"] == "confirmed" and ghee["quantity"]["unit"] == "tbsp"
    c01_v2 = by_id(v2["clarifications"])["c-01"]
    assert c01_v2["status"] == "answered" and c01_v2["answer"]["optionId"] == item["optionId"]
    assert (v2["version"], v2["parentVersion"], v2["createdBy"]) == (2, 1, "user")
    # nothing else changed
    assert v1["steps"] == v2["steps"]
    for a, b in zip(v1["ingredients"], v2["ingredients"], strict=True):
        if a["lexiconId"] != "ghee":
            assert a == b


def test_frame_ids_are_pts_milliseconds_and_images_exist(bundle):
    assert load("frames.json") == bundle["frames"]
    for f in bundle["frames"]:
        assert f["id"] == f"f-{round(f['tS'] * 1000):06d}"
        assert (FIX / "frames" / f"{f['id']}.jpg").is_file()


def test_vision_responses_cite_only_given_frames(bundle):
    frames = {f["id"] for f in bundle["frames"]}
    responses = sorted((FIX / "vision_responses").glob("*.json"))
    assert responses
    for p in responses:
        r = json.loads(p.read_text(encoding="utf-8"))
        assert set(r["frame_ids"]) <= frames and len(r["frame_ids"]) <= MAX_FRAMES_PER_CALL, p.name
        for o in r["observations"]:
            assert set(o["frame_ids"]) <= set(r["frame_ids"]), p.name
        assert {"smell", "temperature"} <= set(r["not_observable"])


def test_transcribe_raw_parses_to_the_transcript_words():
    """Pronunciation items give words; punctuation attaches to the previous word with no new
    offsets."""
    items = load("transcribe_raw.json")["results"]["items"]
    words = []
    for it in items:
        if it["type"] == "punctuation":
            assert "start_time" not in it and "end_time" not in it
            words[-1]["w"] += it["alternatives"][0]["content"]
        else:
            words.append(
                {
                    "w": it["alternatives"][0]["content"],
                    "startS": float(it["start_time"]),
                    "endS": float(it["end_time"]),
                    "confidence": float(it["alternatives"][0]["confidence"]),
                }
            )
    expected = [w for u in load("transcript.json")["utterances"] for w in u["words"]]
    assert words == expected


def test_text_original_is_never_overwritten(bundle):
    raw = by_id(load("transcript.json")["utterances"])
    for u in bundle["transcript"]["utterances"]:
        assert u["textOriginal"] == raw[u["id"]]["textOriginal"]
        assert raw[u["id"]]["textCorrected"] is None and raw[u["id"]]["translationEn"] is None
        assert u["translationEn"]
    corrected = [u for u in bundle["transcript"]["utterances"] if u["textCorrected"]]
    assert corrected and all(u["textCorrected"] != u["textOriginal"] for u in corrected)


SENTENCE_END = ("।", ".", "?", "!")


def test_utterances_follow_the_grouping_rules(bundle):
    """AI_PIPELINE.md §2.2: split on a pause >= 0.6 s, on sentence-final punctuation, or at 12 s."""
    utts = bundle["transcript"]["utterances"]
    assert [u["id"] for u in utts] == [f"u-{i:04d}" for i in range(1, len(utts) + 1)]
    for a, b in itertools.pairwise(utts):
        assert b["startS"] - a["endS"] >= 0.6 or a["words"][-1]["w"].endswith(SENTENCE_END), (
            a["id"],
            b["id"],
        )
    for u in utts:
        assert u["endS"] - u["startS"] <= 12.0
        for w1, w2 in itertools.pairwise(
            u["words"]
        ):  # nothing inside an utterance should have split it
            assert w2["startS"] - w1["endS"] < 0.6 and not w1["w"].endswith(SENTENCE_END), u["id"]
        assert u["lowConfidenceSpans"] == [w["w"] for w in u["words"] if w["confidence"] < 0.6]
        assert " ".join(w["w"] for w in u["words"]) == u["textOriginal"]


def test_one_job_fixture_per_status():
    statuses = {
        "CREATED",
        "UPLOADED",
        "QUEUED",
        "TRANSCRIBING",
        "EXTRACTING",
        "ANALYZING",
        "VALIDATING",
        "NEEDS_REVIEW",
        "READY",
        "FAILED",
        "CANCELLED",
    }
    jobs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in FIX.glob("job_*.json")}
    assert {j["status"] for j in jobs.values()} == statuses
    assert jobs["job_failed_retryable"]["error"]["retryable"] is True
    assert jobs["job_needs_review"]["currentRecipeVersion"] == 1
    assert jobs["job_ready"]["currentRecipeVersion"] == 2
    for name, j in jobs.items():
        assert re.fullmatch(r"job_[0-9a-hjkmnp-tv-z]{26}", j["id"]), name
        assert j["consent"]["given"] is True, name
