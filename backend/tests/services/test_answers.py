"""AnswerApplier + recipe invariants against M3's golden fixtures (handoff M2.7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.app.contracts.enums import ClarificationStatus, Provenance, QtyStatus
from backend.app.contracts.errors import ApiError
from backend.app.contracts.models import AnswersRequest, EvidenceBundle, Recipe
from backend.app.services.answers import AnswerApplier
from backend.app.services.recipe_invariants import check_recipe

FIX = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
NOW = "2026-12-20T09:00:00.000Z"
DURATION = 136.4


def _load(name: str) -> Any:
    return json.loads((FIX / name).read_text())


@pytest.fixture(scope="module")
def v1() -> Recipe:
    return Recipe.model_validate(_load("recipe_v1.json"))


@pytest.fixture(scope="module")
def bundle() -> EvidenceBundle:
    return EvidenceBundle.model_validate(_load("evidence_bundle.json"))


def _apply(v1: Recipe, bundle: EvidenceBundle, **req: Any) -> Recipe:
    body = {"expectedVersion": 1, **req}
    return AnswerApplier(v1, bundle, NOW).apply(AnswersRequest.model_validate(body)).recipe


def _strip_times(r: Recipe) -> dict[str, Any]:
    data = r.model_dump(by_alias=True, mode="json")
    data.pop("createdAt")
    for c in data["clarifications"]:
        if c["answer"]:
            c["answer"].pop("answeredAt")
    return data


def test_fixtures_satisfy_invariants(v1: Recipe, bundle: EvidenceBundle) -> None:
    v2 = Recipe.model_validate(_load("recipe_v2.json"))
    assert check_recipe(v1, bundle, DURATION) == []
    assert check_recipe(v2, bundle, DURATION) == []


def test_golden_answer_gives_recipe_v2(v1: Recipe, bundle: EvidenceBundle) -> None:
    req = AnswersRequest.model_validate(_load("answers_c01_tbsp.json"))
    got = AnswerApplier(v1, bundle, NOW).apply(req).recipe
    want = Recipe.model_validate(_load("recipe_v2.json"))
    assert _strip_times(got) == _strip_times(want)
    assert v1.version == 1 and v1.clarifications[0].status is ClarificationStatus.OPEN  # untouched


def _ghee(r: Recipe) -> Any:
    return next(i for i in r.ingredients if i.id == "i-02")


def test_custom_answer_is_confirmed(v1: Recipe, bundle: EvidenceBundle) -> None:
    # even a well-formed "observed" quantity from a user is stored as confirmed
    custom = {"amount": 2.0, "unit": "tsp", "status": "observed", "evidenceIds": ["e-0004"]}
    r = _apply(
        v1,
        bundle,
        answers=[{"clarificationId": "c-01", "choice": "custom", "customQuantity": custom}],
    )
    q = _ghee(r).quantity
    assert (q.status, q.amount, q.unit.value, q.clarification_id) == (  # type: ignore[union-attr]
        QtyStatus.CONFIRMED,
        2.0,
        "tsp",
        "c-01",
    )
    assert q.evidence_ids == ["e-0004"]


def test_keep_approximate_leaves_quantity(v1: Recipe, bundle: EvidenceBundle) -> None:
    r = _apply(v1, bundle, answers=[{"clarificationId": "c-01", "choice": "keep_approximate"}])
    assert _ghee(r).quantity == _ghee(v1).quantity
    assert r.clarifications[0].status is ClarificationStatus.ANSWERED
    assert r.validation.status.value == "passed"


@pytest.mark.parametrize(
    ("answer", "match"),
    [
        ({"clarificationId": "c-99", "choice": "confirm"}, "Unknown clarification"),
        ({"clarificationId": "c-01", "choice": "option", "optionId": "opt-9"}, "Unknown option"),
        ({"clarificationId": "c-01", "choice": "unknown"}, "not an allowed answer"),
        ({"clarificationId": "c-01", "choice": "custom"}, "customQuantity is required"),
        ({"clarificationId": "c-01", "choice": "correct_text", "text": "x"}, "Cannot correct"),
    ],
)
def test_bad_answers(
    v1: Recipe, bundle: EvidenceBundle, answer: dict[str, Any], match: str
) -> None:
    with pytest.raises(ApiError, match=match) as e:
        _apply(v1, bundle, answers=[answer])
    assert e.value.status == 400


def test_answering_twice_is_rejected(v1: Recipe, bundle: EvidenceBundle) -> None:
    once = _apply(v1, bundle, answers=[{"clarificationId": "c-01", "choice": "keep_approximate"}])
    with pytest.raises(ApiError, match="already answered"):
        _apply(once, bundle, answers=[{"clarificationId": "c-01", "choice": "keep_approximate"}])


# ---------------------------------------------------------------- edits
def test_user_can_never_set_observed_or_estimated(v1: Recipe, bundle: EvidenceBundle) -> None:
    for status, extra in (
        ("observed", {}),
        ("estimated", {"vagueUnit": "pinch"}),
    ):
        q = {
            "amount": 1.0,
            "unit": "cup" if status == "observed" else None,
            "status": status,
            **extra,
        }
        with pytest.raises(ApiError, match="confirmed or unknown"):
            _apply(
                v1,
                bundle,
                edits=[{"op": "update_ingredient", "targetId": "i-03", "value": {"quantity": q}}],
            )


def test_update_ingredient_quantity_creates_user_clarification(
    v1: Recipe, bundle: EvidenceBundle
) -> None:
    q = {"amount": 1.0, "unit": "l", "status": "confirmed"}
    r = _apply(
        v1,
        bundle,
        edits=[
            {
                "op": "update_ingredient",
                "targetId": "i-03",
                "value": {"quantity": q, "name": "Full-cream milk"},
            }
        ],
    )
    milk = next(i for i in r.ingredients if i.id == "i-03")
    assert milk.name == "Full-cream milk" and milk.quantity.status is QtyStatus.CONFIRMED
    clar = next(c for c in r.clarifications if c.id == milk.quantity.clarification_id)
    assert clar.id == "c-u01" and clar.status is ClarificationStatus.ANSWERED and not clar.blocking
    assert clar.evidence_ids and check_recipe(r, bundle, DURATION) == []


def test_remove_ingredient_updates_steps_and_clarifications(
    v1: Recipe, bundle: EvidenceBundle
) -> None:
    r = _apply(v1, bundle, edits=[{"op": "remove_ingredient", "targetId": "i-02", "value": {}}])
    assert all(i.id != "i-02" for i in r.ingredients)
    assert all("i-02" not in s.ingredient_ids for s in r.steps)
    assert all(c.target.id != "i-02" for c in r.clarifications)
    assert check_recipe(r, bundle, DURATION) == []
    assert r.validation.status.value == "passed"  # the only blocking question went with it


def test_step_edits_and_reorder(v1: Recipe, bundle: EvidenceBundle) -> None:
    order = [s.id for s in v1.steps][::-1]
    r = _apply(
        v1,
        bundle,
        edits=[
            {"op": "update_step", "targetId": "s-02", "value": {"instructionEn": "Sauté gently."}},
            {"op": "remove_step", "targetId": "s-04", "value": {}},
            {"op": "update_title", "targetId": None, "value": {"title": "Dadi's halwa"}},
        ],
    )
    assert next(s for s in r.steps if s.id == "s-02").instruction_en == "Sauté gently."
    assert [s.order for s in r.steps] == list(range(1, len(v1.steps)))
    assert r.title == "Dadi's halwa"
    applier = AnswerApplier(v1, bundle, NOW)
    req = {
        "expectedVersion": 1,
        "edits": [{"op": "reorder_steps", "targetId": None, "value": {"order": order}}],
    }
    flipped = applier.apply(AnswersRequest.model_validate(req)).recipe
    assert [s.id for s in flipped.steps] == order and applier.reordered
    assert check_recipe(flipped, bundle, DURATION, check_start_order=False) == []
    assert check_recipe(flipped, bundle, DURATION) != []  # the timeline order is broken


def test_add_ingredient(v1: Recipe, bundle: EvidenceBundle) -> None:
    unknown = {"status": "unknown"}
    r = _apply(
        v1,
        bundle,
        edits=[
            {
                "op": "add_ingredient",
                "targetId": None,
                "value": {"name": "Almonds", "quantity": unknown},
            }
        ],
    )
    added = r.ingredients[-1]
    assert (added.id, added.name, added.provenance) == ("i-06", "Almonds", Provenance.USER)
    confirmed = {"amount": 10.0, "unit": "piece", "status": "confirmed"}
    with pytest.raises(ApiError) as e:  # no evidence to cite (m2-work.md O16)
        _apply(
            v1,
            bundle,
            edits=[
                {
                    "op": "add_ingredient",
                    "targetId": None,
                    "value": {"name": "Almonds", "quantity": confirmed},
                }
            ],
        )
    assert e.value.status == 422


@pytest.mark.parametrize(
    "edit",
    [
        {"op": "update_step", "targetId": "s-99", "value": {"instructionEn": "x"}},
        {"op": "remove_ingredient", "targetId": "i-99", "value": {}},
        {"op": "reorder_steps", "targetId": None, "value": {"order": ["s-01"]}},
        {"op": "update_title", "targetId": None, "value": {"title": "  "}},
        {"op": "update_step", "targetId": "s-01", "value": {"bogus": 1}},
    ],
)
def test_bad_edits(v1: Recipe, bundle: EvidenceBundle, edit: dict[str, Any]) -> None:
    with pytest.raises(ApiError) as e:
        _apply(v1, bundle, edits=[edit])
    assert e.value.status == 400


def test_change_summary_and_version_fields(v1: Recipe, bundle: EvidenceBundle) -> None:
    r = _apply(
        v1, bundle, edits=[{"op": "update_title", "targetId": None, "value": {"title": "X"}}]
    )
    assert (r.version, r.parent_version, r.created_by.value) == (2, 1, "user")
    assert r.change_summary == "Renamed the recipe."
