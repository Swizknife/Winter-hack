"""The JSON Schema a model is given, and reading its answer back.

Bedrock's structured outputs accept a subset of JSON Schema and refuse the whole request otherwise
(checked 2026-12-18, see docs/MODEL_STRATEGY.md §2): every object must be closed, number ranges and
string lengths are not allowed, at most 12 properties may be optional and at most 16 may be unions
(``str | None`` is one). ``request_schema`` turns a pydantic model into that subset. What the subset
cannot say is still checked by pydantic when the answer is read.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

M = TypeVar("M", bound=BaseModel)
MAX_OPTIONAL = 12
MAX_UNIONS = 16
# Titles and defaults are noise, and a description here is a docstring written for developers: the
# prompt is where the model is told what a field means.
_DROP = {"title", "default", "description", "examples"}
_UNSUPPORTED = {
    *("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"),
    *("minLength", "maxLength", "minItems", "maxItems", "uniqueItems", "format"),
}


def _clean(node: Any) -> Any:
    if isinstance(node, list):
        return [_clean(n) for n in node]
    if not isinstance(node, dict):
        return node
    low, high = node.get("minimum"), node.get("maximum")
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROP or key in _UNSUPPORTED:
            continue
        if key in ("properties", "$defs"):  # here the keys are names, "title" included
            out[key] = {name: _clean(sub) for name, sub in value.items()}
        else:
            out[key] = _clean(value)
    if out.get("type") == "integer" and isinstance(low, int) and isinstance(high, int):
        if 0 <= high - low <= 20:
            out["enum"] = list(range(low, high + 1))
    if out.get("type") == "object":
        if out.get("additionalProperties") is not False:
            raise TypeError("a structured output cannot have a dict with free keys")
        out["required"] = list(out.get("properties", {}))
    return out


@lru_cache(maxsize=32)
def _schema(model: type[BaseModel]) -> str:
    return json.dumps(_clean(model.model_json_schema(by_alias=True)), ensure_ascii=False)


def request_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The schema to send. Every property is required: one that may be empty is a union with null,
    or a list."""
    schema: dict[str, Any] = json.loads(_schema(model))
    return schema


def _properties(node: Any) -> Iterator[tuple[bool, dict[str, Any]]]:
    """(required, schema) of every property at any depth."""
    if isinstance(node, dict):
        for name, sub in node.get("properties", {}).items():
            yield name in node.get("required", []), sub
        for key, sub in node.items():
            yield from (
                (p for s in sub.values() for p in _properties(s))
                if key in ("properties", "$defs")
                else _properties(sub)
            )
    elif isinstance(node, list):
        for sub in node:
            yield from _properties(sub)


def complexity(schema: dict[str, Any]) -> tuple[int, int]:
    """(optional properties, union properties), to compare with Bedrock's limits."""
    found = list(_properties(schema))
    unions = sum("anyOf" in sub or isinstance(sub.get("type"), list) for _, sub in found)
    return sum(not required for required, _ in found), unions


def _match_case(value: Any, node: dict[str, Any], defs: dict[str, Any]) -> Any:
    """``value`` with every enum string in the spelling of the schema. A model may return an enum
    value with other capitals than the schema has."""
    if "$ref" in node:
        node = defs[node["$ref"].rsplit("/", 1)[-1]]
    for option in node.get("anyOf", []):
        value = _match_case(value, option, defs)
    if isinstance(value, dict):
        known = node.get("properties", {})
        return {k: _match_case(v, known[k], defs) if k in known else v for k, v in value.items()}
    if isinstance(value, list) and "items" in node:
        return [_match_case(v, node["items"], defs) for v in value]
    if isinstance(value, str):
        options = [*node.get("enum", []), *([node["const"]] if "const" in node else [])]
        if value not in options:
            same = [o for o in options if isinstance(o, str) and o.casefold() == value.casefold()]
            return same[0] if len(same) == 1 else value
    return value


def read_answer[M: BaseModel](model: type[M], text: str) -> M:
    """The model's JSON text as ``model``. Raises pydantic's ``ValidationError`` when it does not
    fit."""
    try:
        return model.model_validate_json(text)
    except ValidationError:
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise
        schema = request_schema(model)
        fixed = _match_case(data, schema, schema.get("$defs", {}))
        if fixed == data:
            raise
        return model.model_validate_json(json.dumps(fixed))


def first_object(text: str) -> str:
    """The first JSON object in ``text``, for models that cannot be held to a schema and may wrap
    their answer in words. The text itself when there is none."""
    start = text.find("{")
    if start < 0:
        return text
    try:
        _, end = json.JSONDecoder().raw_decode(text, start)
    except ValueError:
        return text
    return text[start:end]
