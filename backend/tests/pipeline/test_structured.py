"""The JSON Schemas sent to Bedrock, and reading answers back (agents/structured.py)."""

from __future__ import annotations

import json
from typing import Any, Literal

import pytest
from pydantic import BaseModel, Field, ValidationError

from backend.app.pipeline.agents.structured import (
    MAX_OPTIONAL,
    MAX_UNIONS,
    complexity,
    first_object,
    read_answer,
    request_schema,
)
from backend.app.pipeline.schemas.base import SchemaModel
from backend.app.pipeline.schemas.draft import RecipeDraft
from backend.app.pipeline.schemas.speech import SpeechNormalizationOutput
from backend.app.pipeline.schemas.verdicts import ClaimVerdicts
from backend.app.pipeline.schemas.vision import VisionWindowOutput
from backend.eval.judges.judge import JudgeScores, SameIngredient

ASKED = [
    SpeechNormalizationOutput,
    VisionWindowOutput,
    RecipeDraft,
    ClaimVerdicts,
    JudgeScores,
    SameIngredient,
]
REFUSED = {
    *("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"),
    *("minLength", "maxLength", "minItems", "maxItems", "default"),
}


def objects(node: Any) -> list[dict[str, Any]]:
    """Every schema node that is a dict, names of properties left out."""
    if isinstance(node, list):
        return [o for n in node for o in objects(n)]
    if not isinstance(node, dict):
        return []
    below = [
        o
        for k, v in node.items()
        for o in (
            [x for sub in v.values() for x in objects(sub)]
            if k in ("properties", "$defs")
            else objects(v)
        )
    ]
    return [node, *below]


@pytest.mark.parametrize("model", ASKED, ids=lambda m: m.__name__)
def test_every_schema_we_ask_for_is_within_bedrocks_limits(model: type[BaseModel]) -> None:
    schema = request_schema(model)
    nodes = objects(schema)
    assert not REFUSED & {key for node in nodes for key in node}
    for node in nodes:
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
    optional, unions = complexity(schema)
    assert optional <= MAX_OPTIONAL and unions <= MAX_UNIONS


def test_a_small_number_range_becomes_a_list_of_choices() -> None:
    score = request_schema(JudgeScores)["properties"]["faithfulness"]
    assert score == {"type": "integer", "enum": [1, 2, 3, 4, 5]}


def test_property_names_that_look_like_keywords_are_kept() -> None:
    class Odd(SchemaModel):
        title: str = Field(max_length=5)
        default: int
        minimum: float | None

    schema = request_schema(Odd)
    assert schema["properties"] == {
        "title": {"type": "string"},
        "default": {"type": "integer"},
        "minimum": {"anyOf": [{"type": "number"}, {"type": "null"}]},
    }
    with pytest.raises(ValidationError):  # what the schema cannot say is checked here
        read_answer(Odd, '{"title": "too long", "default": 1, "minimum": null}')


def test_a_dict_with_free_keys_is_refused_before_bedrock_does() -> None:
    class Free(SchemaModel):
        words: dict[str, str]

    with pytest.raises(TypeError, match="free keys"):
        request_schema(Free)


class Inner(SchemaModel):
    kind: Literal["tsp", "tbsp"]


class Outer(SchemaModel):
    items: list[Inner]
    state: Literal["open", "Closed"] | None
    words: str


def test_enum_values_come_back_in_our_spelling_and_text_is_left_alone() -> None:
    said = {"items": [{"kind": "TSP"}, {"kind": "tbsp"}], "state": "closed", "words": "TSP"}
    found = read_answer(Outer, json.dumps(said))
    assert [i.kind for i in found.items] == ["tsp", "tbsp"]
    assert (found.state, found.words) == ("Closed", "TSP")


@pytest.mark.parametrize("text", ["", "[]", '{"items": [', '{"items": [{"kind": "cup"}]}'])
def test_what_does_not_fit_is_a_validation_error(text: str) -> None:
    with pytest.raises(ValidationError):
        read_answer(Outer, text)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ('{"a": 1}', '{"a": 1}'),
        ('Sure!\n```json\n{"a": {"b": "}"}}\n```\nBye {}', '{"a": {"b": "}"}}'),
        ("no json", "no json"),
        ('cut {"a": ', 'cut {"a": '),
    ],
)
def test_the_first_object_in_a_text(text: str, found: str) -> None:
    assert first_object(text) == found
