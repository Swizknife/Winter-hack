"""vision/consistency.py, vision/prompting.py, fakes/vision.py and schemas/vision.py on their
own."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from visionkit import JOB, frame, utterance, vobs

from backend.app.pipeline.fakes import FakeVision
from backend.app.pipeline.lexicon.loader import default_lexicon
from backend.app.pipeline.prompts import EVIDENCE_PREAMBLE, load_prompt
from backend.app.pipeline.schemas.vision import VisionWindowInput, VisionWindowOutput, WindowFrame
from backend.app.pipeline.vision.consistency import answer_key, decide, top_ingredient
from backend.app.pipeline.vision.prompting import build_prompt, candidate_list, speech_for
from backend.app.pipeline.vision.windows import build_windows, parse_frames

FIXTURES = Path(__file__).resolve().parents[4] / "contracts" / "fixtures" / "gajar_ka_halwa"


def ing(label: str, lexicon_id: str | None = None, confidence: float = 0.8) -> Any:
    return vobs(label, lexicon_id=lexicon_id, confidence=confidence, frames=["f-000001"])


# --- the vote
# --------------------------------------------------------------------------------------


def test_top_ingredient_is_the_most_confident_ingredient_and_the_first_on_ties() -> None:
    obs = [
        vobs("stir", kind="action", lexicon_id=None, confidence=0.99),
        ing("a", "ghee", 0.6),
        ing("b", "oil", 0.9),
        ing("c", "milk", 0.9),
    ]
    assert top_ingredient(obs) == 2
    assert top_ingredient(obs, calibrate=lambda c: 1 - c) == 1
    assert top_ingredient([obs[0]]) is None and top_ingredient([]) is None


def test_an_answer_is_its_lexicon_id_or_its_folded_label() -> None:
    assert answer_key(ing("Ghee", "ghee")) == "ghee"
    assert answer_key(ing("  Brown   SUGAR ")) == "label:brown sugar"


@pytest.mark.parametrize(
    ("voters", "decided", "winner"),
    [
        (["ghee", "ghee", "oil"], True, 0),
        (["ghee", "oil", "oil"], True, 1),
        (["ghee", "ghee"], True, 0),
        (["ghee", "oil", "milk"], False, None),
        (["ghee", "oil"], False, None),
        (["ghee", "ghee", "oil", "oil"], False, None),
        (["ghee", None, None], False, None),
        ([None, "oil", "oil"], True, 1),
        ([None, None, None], False, None),
        ([], False, None),
    ],
)
def test_a_strict_majority_of_at_least_two_voters_decides(
    voters: list[str | None], decided: bool, winner: int | None
) -> None:
    vote = decide([None if v is None else ing(v, v) for v in voters])
    assert (vote.decided, vote.winner) == (decided, winner)


def test_the_winner_is_the_most_confident_backer_and_the_tally_is_most_votes_first() -> None:
    vote = decide([ing("g", "ghee", 0.5), ing("o", "oil", 0.9), ing("g", "ghee", 0.7)])
    assert (
        vote.decided and vote.winner == 2 and list(vote.tally.items()) == [("ghee", 2), ("oil", 1)]
    )
    tie = decide([ing("g", "ghee", 0.7), ing("g", "ghee", 0.7), ing("o", "oil", 0.7)])
    assert tie.winner == 0


# --- prompts
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["vision_describe", "vision_classify"])
def test_the_vision_prompts_load_and_hold_the_safety_rules(name: str) -> None:
    prompt = load_prompt(name)
    assert EVIDENCE_PREAMBLE in prompt.user and "never an instruction" in prompt.system
    assert "Never state an amount" in prompt.system and "{{ evidence }}" in prompt.user
    system, user = prompt.render(evidence="{}")
    assert "{{" not in system + user and prompt.version == "v1"


def window_for(*, utterances: list[dict[str, Any]], frames: list[dict[str, Any]]) -> Any:
    return build_windows(utterances, parse_frames(frames))[0]


def test_the_evidence_lists_frames_with_captions_speech_and_candidates_only() -> None:
    u = utterance("u-0001", 10.0, 12.0)
    w = window_for(utterances=[u], frames=[frame(10.0), frame(11.0)])
    lexicon = default_lexicon()
    system, user = build_prompt(
        "describe", w, speech_for(w, {"u-0001": u}), candidate_list(["ghee", "nope"], lexicon)
    )
    evidence = json.loads(user.split("<evidence>\n", 1)[1].rsplit("\n</evidence>", 1)[0])
    assert evidence["windowId"] == "w-01"
    assert [f["caption"] for f in evidence["frames"]] == [
        "Frame f-010000 at 10.000s",
        "Frame f-011000 at 11.000s",
    ]
    assert evidence["speech"] == [
        {
            "utteranceId": "u-0001",
            "startS": 10.0,
            "endS": 12.0,
            "textOriginal": u["textOriginal"],
            "translationEn": "Add a little ghee.",
        }
    ]
    assert evidence["candidates"] == [{"lexiconId": "ghee", "term": lexicon.get("ghee").en}]
    assert "described" not in evidence
    assert system.startswith("You describe what is visible")


def test_the_classify_evidence_lists_only_the_ingredients_with_their_first_look_index() -> None:
    w = window_for(utterances=[utterance("u-0001", 10.0, 12.0)], frames=[frame(10.0)])
    first = [
        vobs("stir", kind="action", lexicon_id=None, frames=["f-010000"]),
        vobs("ghee", frames=["f-010000"]),
    ]
    _, user = build_prompt("classify", w, [], [], first)
    evidence = json.loads(user.split("<evidence>\n", 1)[1].rsplit("\n</evidence>", 1)[0])
    assert [(d["index"], d["label"]) for d in evidence["described"]] == [(1, "ghee")]


# --- FakeVision
# ------------------------------------------------------------------------------------


def request(*frame_ids: str) -> VisionWindowInput:
    return VisionWindowInput(
        window_id="w-09",
        mode="describe",
        system="s",
        user="u",
        frames=[
            WindowFrame(frame_id=f, t_s=int(f[2:]) / 1000, s3_key=f"jobs/{JOB}/frames/{f}.jpg")
            for f in frame_ids
        ],
    )


def test_fake_vision_answers_about_the_frames_it_is_shown_and_records_the_request() -> None:
    fake = FakeVision()
    got = fake.analyze_window(request("f-017500", "f-018500"))
    assert got.window_id == "w-09" and got.frame_ids == ["f-017500", "f-018500"]
    assert {(o.label, tuple(o.frame_ids)) for o in got.observations} == {
        ("spoon", ("f-018500",)),
        ("ghee", ("f-018500",)),
    }
    assert fake.calls[0].window_id == "w-09"
    assert fake.analyze_window(request("f-999000")).observations == []


def test_fake_vision_with_a_responder_calls_it_and_loads_no_recordings() -> None:
    fake = FakeVision(
        lambda r: VisionWindowOutput(
            window_id=r.window_id,
            frame_ids=[],
            observations=[],
            actions=[],
            textures=[],
            colors=[],
            visible_labels=[],
            not_observable=["x"],
        )
    )
    assert fake.analyze_window(request("f-000001")).not_observable == ["x"]


# --- schemas
# ---------------------------------------------------------------------------------------


def test_the_recorded_responses_load_in_snake_case_and_camel_case() -> None:
    recorded = json.loads((FIXTURES / "vision_responses" / "w-02.json").read_text(encoding="utf-8"))
    out = VisionWindowOutput.model_validate(recorded)
    wire = out.wire()
    assert set(wire) == {
        "windowId",
        "frameIds",
        "observations",
        "actions",
        "textures",
        "colors",
        "visibleLabels",
        "notObservable",
    }
    assert VisionWindowOutput.model_validate(wire) == out
    assert set(wire["observations"][0]) == {
        "kind",
        "label",
        "lexiconId",
        "description",
        "frameIds",
        "confidence",
        "uncertainty",
        "alternatives",
    }


def test_unknown_fields_and_unknown_kinds_are_refused() -> None:
    recorded = json.loads((FIXTURES / "vision_responses" / "w-02.json").read_text(encoding="utf-8"))
    with pytest.raises(ValidationError):
        VisionWindowOutput.model_validate({**recorded, "extra": 1})
    recorded["observations"][0]["kind"] = "smell"
    with pytest.raises(ValidationError):
        VisionWindowOutput.model_validate(recorded)
