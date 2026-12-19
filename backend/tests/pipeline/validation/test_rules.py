"""validation/{evidence,quantity,rules}.py (docs/AI_PIPELINE.md §2.9 step 1; INTEGRATION_CONTRACT
§5.4)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from recipekit import JOB, cook, do, draft, ing, qty, say, scene, see

from backend.app.contracts.models import Quantity
from backend.app.pipeline.keys import frames_coarse_key, recipe_draft_key

# --- the contract's Quantity
# -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"status": "estimated", "amount": 1, "unit": "tbsp"},
        {"status": "estimated", "amount": 1},
        {"status": "observed", "amount": 1, "unit": "g", "evidenceIds": []},
        {"status": "observed", "unit": "g", "evidenceIds": ["e-0001"]},
        {"status": "unknown", "amount": 2},
        {"status": "confirmed", "amount": 1, "unit": "g"},
        {
            "status": "observed",
            "amount": 1,
            "unit": "g",
            "vagueUnit": "pinch",
            "evidenceIds": ["e-0001"],
        },
        {"status": "observed", "amount": 0, "unit": "g", "evidenceIds": ["e-0001"]},
    ],
)
def test_quantities_that_must_never_exist_cannot_be_built(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Quantity.model_validate(bad)


# --- which amounts survive
# -------------------------------------------------------------------------


def amount_after(
    text: str, food: str, claim: dict[str, Any], **scene_kw: Any
) -> tuple[dict[str, Any], list[Any]]:
    store = scene(
        [say(1, 10.0, 12.0, text)], [see(1, 10.5, f"{food} in pan", food=food)], **scene_kw
    )
    result = cook(
        store,
        draft(
            [
                ing(
                    "x",
                    food,
                    ["@u-0001", f"@v:{food} in pan"],
                    {**claim, "evidenceIds": ["@u-0001"]},
                )
            ],
            [do("Cook it.", ["@u-0001"], ["x"])],
        ),
    )
    return result.ingredient(food)["quantity"], result.questions()


@pytest.mark.parametrize(
    ("text", "food", "amount", "unit", "kept"),
    [
        ("500 gram गाजर लो", "carrot", 500, "g", (500, "g", "500 gram")),
        ("आधा किलो गाजर लो", "carrot", 500, "g", (0.5, "kg", "आधा किलो")),  # the cook's unit wins
        ("गाजर 500 gram और चीनी 200 gram", "sugar", 200, "g", (200, "g", "200 gram")),
        ("500 gram गाजर और 200 gram चीनी", "carrot", 500, "g", (500, "g", "500 gram")),
        ("दो प्याज काटो", "onion", 2, "piece", (2, "piece", "दो")),
        ("2 tablespoon घी डालो", "ghee", 2, "tbsp", (2, "tbsp", "2 tablespoon")),
    ],
)
def test_an_exact_amount_that_was_said_for_this_ingredient_is_observed(
    text: str, food: str, amount: float, unit: str, kept: tuple[float, str, str]
) -> None:
    q, questions = amount_after(text, food, qty("observed", amount, unit))
    assert (q["amount"], q["unit"], q["descriptorOriginal"], q["status"]) == (*kept, "observed")
    assert q["evidenceIds"] == ["e-0001"] and questions == []


@pytest.mark.parametrize(
    ("text", "food", "amount", "unit", "status", "left"),
    [
        (
            "500 gram गाजर और चीनी डालो",
            "sugar",
            500,
            "g",
            "unknown",
            (None, None, None),
        ),  # the carrots' number
        (
            "गाजर 500 gram और चीनी 200 gram",
            "sugar",
            500,
            "g",
            "estimated",
            (None, None, "200 gram"),
        ),
        ("500 gram गाजर लो", "carrot", 400, "g", "estimated", (None, None, "500 gram")),
        ("500 gram गाजर लो", "carrot", 500, "kg", "estimated", (None, None, "500 gram")),
        ("2 tablespoon घी डालो", "ghee", 2, "tsp", "estimated", (None, None, "2 tablespoon")),
        ("400-500 gram गाजर लो", "carrot", 400, "g", "estimated", (None, None, "400-500 gram")),
        ("दो चम्मच चीनी डालो", "sugar", 2, "tbsp", "estimated", (2, "spoonful", "दो चम्मच")),
        ("एक कप दूध डालो", "milk", 1, "cup", "estimated", (1, "cup_unspecified", "एक कप")),
        ("थोड़ा सा घी डाल दो", "ghee", 1, "tbsp", "estimated", (None, "thoda_sa", "थोड़ा सा")),
        ("अब चीनी डालो", "sugar", 100, "g", "unknown", (None, None, None)),
    ],
)
def test_an_exact_amount_that_was_not_said_for_it_is_refused_and_asked(
    text: str, food: str, amount: float, unit: str, status: str, left: tuple[Any, Any, Any]
) -> None:
    q, questions = amount_after(text, food, qty("observed", amount, unit))
    assert (q["status"], q["unit"]) == (status, None)
    assert (q["amount"], q["vagueUnit"], q["descriptorOriginal"]) == left
    assert len(questions) == 1 and questions[0]["blocking"] and q["clarificationId"] == "c-01"


def test_two_chammach_with_no_size_becomes_estimated_plus_a_question() -> None:
    q, [c] = amount_after(
        "दो चम्मच चीनी डालो", "sugar", qty("estimated", 2, vague="spoonful", words="दो चम्मच")
    )
    assert (q["status"], q["amount"], q["vagueUnit"]) == ("estimated", 2, "spoonful")
    assert c["question"] == (
        "At 00:10, the cook added 2 spoonfuls of x. Was it 2 teaspoons, 2 tablespoons, another "
        "amount, "
        "or should we leave it as 2 spoonfuls?"
    )
    assert [
        (o["label"], o["quantity"]["amount"], o["quantity"]["unit"], o["quantity"]["status"])
        for o in c["options"]
    ] == [("2 teaspoons", 2, "tsp", "confirmed"), ("2 tablespoons", 2, "tbsp", "confirmed")]
    assert (
        c["blocking"] and c["allowKeepApproximate"] and c["allowCustom"] and not c["allowUnknown"]
    )


def test_estimated_one_tbsp_never_survives() -> None:
    q, questions = amount_after("घी डालो", "ghee", qty("estimated", 1, "tbsp"))
    assert q["status"] == "unknown" and q["unit"] is None and len(questions) == 1


def test_a_count_the_model_got_wrong_is_taken_from_the_speech() -> None:
    q, _ = amount_after("दो चम्मच चीनी डालो", "sugar", qty("estimated", 3, vague="spoonful"))
    assert (q["amount"], q["vagueUnit"]) == (2, "spoonful")


def test_an_amount_the_model_missed_is_kept_when_it_was_said() -> None:
    q, _ = amount_after("दो चम्मच चीनी डालो", "sugar", qty("unknown"))
    assert (q["status"], q["amount"], q["vagueUnit"]) == ("estimated", 2, "spoonful")


def test_a_number_that_the_speech_model_read_differently_supports_nothing() -> None:
    q, _ = amount_after(
        "500 gram गाजर लो", "carrot", qty("observed", 500, "g"), conflicts={"u-0001": "500 gram"}
    )
    assert q["status"] == "unknown"


@pytest.mark.parametrize(
    ("gap", "other", "status"),
    [
        (1.0, "चीनी डालो", "observed"),
        (4.0, "चीनी डालो", "unknown"),
        (1.0, "चीनी और दूध डालो", "unknown"),
    ],
)
def test_an_amount_after_a_pause_belongs_to_the_only_ingredient_named_next_to_it(
    gap: float, other: str, status: str
) -> None:
    store = scene([say(1, 10.0, 12.0, other), say(2, 12.0 + gap, 14.0 + gap, "200 gram लेना है")])
    result = cook(
        store,
        draft(
            [ing("sugar", "sugar", ["@u-0001"], qty("observed", 200, "g", cites=["@u-0002"]))],
            [do("Add it.", ["@u-0001"], ["sugar"])],
        ),
    )
    assert result.ingredient("sugar")["quantity"]["status"] == status


def test_a_number_printed_on_a_label_counts_but_not_one_inferred_from_a_picture() -> None:
    def status(kind: str, description: str) -> str:
        store = scene(
            [say(1, 10.0, 12.0, "घी डालो")],
            [see(1, 10.5, "ghee pack", description, kind=kind, food="ghee")],
        )
        result = cook(
            store,
            draft(
                [
                    ing(
                        "ghee",
                        "ghee",
                        ["@u-0001", "@v:ghee pack"],
                        qty("observed", 500, "g", cites=["@v:ghee pack"]),
                    )
                ],
                [do("Add ghee.", ["@u-0001"], ["ghee"])],
            ),
        )
        return str(result.ingredient("ghee")["quantity"]["status"])

    assert status("label_text", "The pack says 500 g.") == "observed"
    assert status("ingredient", "About 500 g of ghee.") == "unknown"


def test_a_spoon_in_the_picture_gives_one_spoonful_and_no_spoon_gives_only_the_cooks_words() -> (
    None
):
    def quantity(label: str) -> dict[str, Any]:
        store = scene(
            [say(1, 10.0, 12.0, "थोड़ा सा घी डाल दो")], [see(1, 10.5, label, kind="utensil")]
        )
        result = cook(
            store,
            draft(
                [
                    ing(
                        "ghee",
                        "ghee",
                        ["@u-0001", f"@v:{label}"],
                        qty("observed", 1, "tbsp", cites=["@u-0001", f"@v:{label}"]),
                    )
                ],
                [do("Add ghee.", ["@u-0001"], ["ghee"])],
            ),
        )
        return dict(result.ingredient("ghee")["quantity"])

    with_spoon, without = quantity("spoon"), quantity("pan")
    assert (with_spoon["amount"], with_spoon["vagueUnit"], with_spoon["descriptorOriginal"]) == (
        1,
        "spoonful",
        "थोड़ा सा",
    )
    assert (without["amount"], without["vagueUnit"], without["descriptorOriginal"]) == (
        None,
        "thoda_sa",
        "थोड़ा सा",
    )


# --- ingredients
# -----------------------------------------------------------------------------------


def test_an_ingredient_that_its_evidence_does_not_name_is_removed_everywhere() -> None:
    store = scene([say(1, 10.0, 12.0, "अब चीनी डालो", "Now add the sugar.")])
    result = cook(
        store,
        draft(
            [ing("sugar", "sugar", ["@u-0001"]), ing("saffron", "saffron", ["@u-0001"])],
            [do("Add the sugar and saffron.", ["@u-0001"], ["sugar", "saffron"])],
        ),
    )
    assert result.foods() == ["sugar"]
    [step] = result.recipe["steps"]
    assert step["ingredientIds"] == [result.ingredient("sugar")["id"]]
    assert step["instructionEn"] == "Now add the sugar."  # the sentence that named saffron is gone
    assert ("unsupported_claim", "i-02", "removed") in result.codes()


def test_milk_poured_while_the_cook_talks_about_sugar_is_visual_not_spoken() -> None:
    """align matches these two on time alone (its ingredient_conflict case). The recipe must not say
    that milk was mentioned."""
    store = scene(
        [say(1, 10.0, 12.0, "अब चीनी डालो", "Now add the sugar.")],
        [see(1, 10.5, "pour milk", food="milk")],
    )
    result = cook(
        store,
        draft(
            [
                ing("sugar", "sugar", ["@u-0001"]),
                ing("milk", "milk", ["@u-0001", "@v:pour milk"], said="चीनी"),
            ],
            [
                do("Add the sugar.", ["@u-0001"], ["sugar"]),
                do("Pour the milk.", ["@u-0001", "@v:pour milk"], ["milk"]),
            ],
        ),
    )
    milk = result.ingredient("milk")
    assert (milk["provenance"], milk["nameOriginal"]) == ("visual", None)
    assert milk["notes"] == "Seen at 00:10. The cook did not mention it."
    pour = next(s for s in result.recipe["steps"] if milk["id"] in s["ingredientIds"])
    assert (pour["provenance"], pour["sourceUtteranceIds"], pour["instructionOriginal"]) == (
        "visual",
        [],
        None,
    )


def test_the_name_the_cook_used_must_be_a_quote_and_the_lexicon_id_must_exist() -> None:
    store = scene([say(1, 10.0, 12.0, "अब चीनी डालो")])
    result = cook(
        store,
        draft(
            [ing("sugar", "no-such-id", ["@u-0001"], name="Sugar", said="शक्कर")],
            [do("Add it.", ["@u-0001"], ["sugar"])],
        ),
    )
    assert (result.ingredient("sugar")["nameOriginal"], result.foods()) == ("चीनी", ["sugar"])


# --- instructions
# ----------------------------------------------------------------------------------


def step_after(
    instruction: str,
    *,
    text: str = "अब चीनी डालो और पाँच मिनट पकाओ",
    english: str = "Now add the sugar and cook for five minutes.",
    quantity: dict[str, Any] | None = None,
    **step: Any,
) -> tuple[dict[str, Any], list[tuple[str, str, str]]]:
    store = scene([say(1, 10.0, 12.0, text, english)])
    result = cook(
        store,
        draft(
            [ing("sugar", "sugar", ["@u-0001"], quantity)],
            [do(instruction, ["@u-0001"], ["sugar"], **step)],
        ),
    )
    return dict(result.recipe["steps"][0]), result.codes()


@pytest.mark.parametrize(
    "instruction",
    [
        "Add the sugar and cook for 5 minutes.",
        "Add the sugar and cook it for five minutes.",
        "Add the sugar.",
        "Add the sugar and stir until the water dries up.",
    ],
)
def test_an_instruction_that_rests_on_its_evidence_is_kept(instruction: str) -> None:
    step, codes = step_after(instruction)
    assert step["instructionEn"] == instruction and codes == []


@pytest.mark.parametrize(
    "instruction",
    [
        "Add 200 g of sugar.",
        "Add 2 tablespoons of sugar.",
        "Add the sugar and cook for 20 minutes.",
        "Add the sugar and cook for 5-10 minutes.",
        "Add the sugar and bake at 180 degrees.",
        "Add the sugar and almonds.",
        "Add 3 spoons of sugar.",
        "Add the sugar one spoon at a time.",
        "Add the sugar and an almond.",
    ],
)
def test_an_instruction_with_anything_extra_is_replaced_by_what_was_said(instruction: str) -> None:
    step, codes = step_after(instruction)
    assert step["instructionEn"] == "Now add the sugar and cook for five minutes."
    assert ("unsupported_claim", "s-01.instruction", "repaired") in codes


def test_an_instruction_cannot_give_one_ingredient_the_number_of_another() -> None:
    step, codes = step_after(
        "Add 500 g of sugar.",
        text="500 gram गाजर और चीनी डालो",
        english="Add 500 grams of carrots and sugar.",
    )
    assert "500 g of sugar" not in step["instructionEn"] and codes


def test_a_step_whose_translation_is_also_unsupported_is_removed() -> None:
    store = scene([say(1, 10.0, 12.0, "अब चीनी डालो", "Add 100 g of sugar.")])
    result = cook(
        store,
        draft(
            [ing("sugar", "sugar", ["@u-0001"])],
            [do("Add 100 g of sugar.", ["@u-0001"], ["sugar"])],
        ),
    )
    assert result.recipe["steps"] == [] and result.recipe["validation"]["status"] == "failed"
    assert result.outcome.metrics["needs_review"] == 1.0


def test_the_cooks_words_must_be_quotes() -> None:
    step, codes = step_after("Add the sugar.", said="चीनी डाल दीजिए")
    assert step["instructionOriginal"] == "अब चीनी डालो और पाँच मिनट पकाओ"
    assert ("unsupported_claim", "s-01.instruction_original", "repaired") in codes
    assert (
        step_after("Add the sugar.", said="अब चीनी डालो")[0]["instructionOriginal"]
        == "अब चीनी डालो"
    )


@pytest.mark.parametrize(
    ("claim", "kept"),
    [
        ("पाँच मिनट", "पाँच मिनट"),
        ("5 minutes", "पाँच मिनट"),
        ("10 minutes", None),
        ("a while", None),
        (None, None),
    ],
)
def test_a_stated_duration_is_the_cooks_own_words_or_nothing(
    claim: str | None, kept: str | None
) -> None:
    assert step_after("Add the sugar.", time=claim)[0]["statedDuration"] == kept


# --- checkpoints, citations, times
# -----------------------------------------------------------------


def test_a_checkpoint_needs_evidence_that_shows_its_frame() -> None:
    store = scene(
        [say(1, 10.0, 12.0, "चीनी डालो")],
        [
            see(1, 11.0, "glossy sugar", "The sugar looks glossy.", kind="texture"),
            see(2, 40.0, "thick", "It looks thick.", kind="texture"),
        ],
    )
    good = ("It looks glossy", "f-011000", ["@v:glossy sugar"])
    result = cook(
        store,
        draft(
            [ing("sugar", "sugar", ["@u-0001"])],
            [
                do(
                    "Add the sugar.",
                    ["@u-0001"],
                    ["sugar"],
                    points=[
                        good,
                        ("It looks thick", "f-040000", ["@v:glossy sugar"]),
                        ("Golden", "f-999999", ["@v:glossy sugar"]),
                        ("Cooked for 20 minutes", "f-011000", ["@v:glossy sugar"]),
                    ],
                )
            ],
        ),
    )
    [step] = result.recipe["steps"]
    assert [(c["description"], c["frameId"], c["tS"]) for c in step["visualCheckpoints"]] == [
        ("It looks glossy", "f-011000", 11.0)
    ]
    assert set(step["visualCheckpoints"][0]["evidenceIds"]) <= set(step["evidenceIds"])
    assert [t for _, t, _ in result.codes()] == [
        "s-01.checkpoint[1]",
        "s-01.checkpoint[2]",
        "s-01.checkpoint[3]",
    ]


def test_unknown_citations_are_dropped_and_a_claim_with_none_left_is_removed() -> None:
    store = scene([say(1, 10.0, 12.0, "चीनी डालो")])
    result = cook(
        store,
        draft(
            [
                ing("sugar", "sugar", ["@u-0001", "e-9999"]),
                ing("milk", "milk", ["e-7777", "e-8888"]),
            ],
            [do("Add the sugar.", ["@u-0001", "e-9999"], ["sugar"]), do("Stir.", ["e-9999"])],
        ),
    )
    assert result.foods() == ["sugar"] and len(result.recipe["steps"]) == 1
    assert [t for c, t, _ in result.codes() if c == "unknown_evidence_id"] == [
        "i-01",
        "i-02",
        "s-01",
        "s-02",
    ]
    assert ("missing_evidence", "i-02", "removed") in result.codes()
    assert "e-9999" not in str(result.recipe) and "e-9999" not in str(
        store.get_json(recipe_draft_key(JOB))
    )


def test_steps_are_ordered_and_timed_by_their_evidence_not_by_the_model() -> None:
    store = scene([say(1, 10.0, 12.0, "चीनी डालो"), say(2, 30.0, 33.5, "दूध डालो")])
    result = cook(
        store,
        draft(
            [ing("milk", "milk", ["@u-0002"]), ing("sugar", "sugar", ["@u-0001"])],
            [
                do("Add the milk.", ["@u-0002"], ["milk"]),
                do("Add the sugar.", ["@u-0001"], ["sugar"]),
            ],
        ),
    )
    assert [
        (s["id"], s["order"], s["startS"], s["endS"], s["instructionEn"])
        for s in result.recipe["steps"]
    ] == [
        ("s-01", 1, 10.0, 12.0, "Add the sugar."),
        ("s-02", 2, 30.0, 33.5, "Add the milk."),
    ]
    assert [i["id"] for i in result.recipe["ingredients"]] == [
        "i-01",
        "i-02",
    ] and result.foods() == ["sugar", "milk"]


def test_evidence_after_the_end_of_the_video_is_not_used() -> None:
    store = scene([say(1, 10.0, 12.0, "चीनी डालो"), say(2, 90.0, 92.0, "दूध डालो")])
    store.put_json(frames_coarse_key(JOB), {"durationS": 60.0})
    result = cook(
        store,
        draft(
            [ing("sugar", "sugar", ["@u-0001"]), ing("milk", "milk", ["@u-0002"])],
            [
                do("Add the sugar.", ["@u-0001"], ["sugar"]),
                do("Add the milk.", ["@u-0002"], ["milk"]),
            ],
        ),
    )
    assert result.foods() == ["sugar"] and any(
        c == "timestamp_out_of_range" for c, _, _ in result.codes()
    )


# --- title, description, servings
# ------------------------------------------------------------------


def test_title_description_and_servings_must_rest_on_the_evidence() -> None:
    def top(**over: Any) -> dict[str, Any]:
        result = cook(
            scene(
                [
                    say(1, 1.0, 4.0, "दादी वाला गाजर का हलवा, चार लोगों के लिए"),
                    say(2, 10.0, 12.0, "गाजर डालो"),
                ]
            ),
            draft(
                [ing("carrot", "carrot", ["@u-0002"])],
                [do("Add it.", ["@u-0002"], ["carrot"])],
                **over,
            ),
        )
        return {k: result.recipe[k] for k in ("title", "titleOriginal", "description", "servings")}

    assert top(
        title="Dadi's carrot halwa",
        titleOriginal="दादी वाला गाजर का हलवा",
        description="A carrot dish.",
        servings="4 people",
        servingsEvidenceIds=["@u-0001"],
    ) == {
        "title": "Dadi's carrot halwa",
        "titleOriginal": "दादी वाला गाजर का हलवा",
        "description": "A carrot dish.",
        "servings": "4 people",
    }
    assert top(
        title="Almond halwa",
        titleOriginal="बादाम हलवा",
        description="Made with 1 kg of almonds.",
        servings="6 people",
        servingsEvidenceIds=["@u-0001"],
    ) == {"title": "Untitled recipe", "titleOriginal": None, "description": None, "servings": None}
    assert top(title="Halwa", servings="4 people")["servings"] is None  # nothing cited for it
