"""Quantity invariant: contract §5.4. An exact unit is only valid as observed or confirmed."""

import pytest
from pydantic import ValidationError

from backend.app.contracts.enums import QtyStatus, StandardUnit
from backend.app.contracts.models import Quantity

VALID = [
    # (kwargs, why it is valid)
    (dict(amount=500, unit="g", status="observed", evidence_ids=["e-0003"]), "500 g spoken"),
    (
        dict(
            amount=1,
            vague_unit="spoonful",
            descriptor_original="thoda sa",
            status="estimated",
            evidence_ids=["e-0011"],
        ),
        "thoda sa ghee, one spoon",
    ),
    (dict(status="estimated", descriptor_original="andaaz se"), "descriptor only"),
    (
        dict(amount=1, unit="tbsp", status="confirmed", clarification_id="c-01"),
        "user said tablespoon",
    ),
    (
        dict(status="confirmed", clarification_id="c-02", vague_unit="spoonful", amount=1),
        "kept approximate",
    ),
    (dict(status="unknown"), "never shown or said"),
]

INVALID = [
    (
        dict(amount=1, unit="tbsp", status="estimated", vague_unit=None, descriptor_original="x"),
        "estimated with a standard unit",
    ),
    (dict(amount=2, unit="g", status="observed"), "observed without evidence"),
    (dict(unit="g", status="observed", evidence_ids=["e-1"]), "observed without amount"),
    (dict(amount=2, status="observed", evidence_ids=["e-1"]), "observed without unit"),
    (dict(amount=1, unit="tsp", status="confirmed"), "confirmed without clarification id"),
    (dict(status="estimated"), "estimated without vague unit or descriptor"),
    (dict(amount=1, status="unknown"), "unknown with amount"),
    (dict(unit="g", status="unknown"), "unknown with unit"),
    (
        dict(amount=1, unit="g", vague_unit="pinch", status="observed", evidence_ids=["e-1"]),
        "unit and vague_unit together",
    ),
    (dict(amount=0, unit="g", status="observed", evidence_ids=["e-1"]), "zero amount"),
    (dict(amount=-1, unit="g", status="observed", evidence_ids=["e-1"]), "negative amount"),
    (
        dict(amount="500", unit="g", status="observed", evidence_ids=["e-1"]),
        "string amount is not coerced",
    ),
    (dict(amount=1, unit="cupboard", status="observed", evidence_ids=["e-1"]), "unknown unit"),
]


@pytest.mark.parametrize("kwargs,_why", VALID)
def test_valid_quantities(kwargs, _why):
    Quantity.model_validate(kwargs)


@pytest.mark.parametrize("kwargs,_why", INVALID)
def test_invalid_quantities(kwargs, _why):
    with pytest.raises(ValidationError):
        Quantity.model_validate(kwargs)


@pytest.mark.parametrize("unit", list(StandardUnit))
def test_every_standard_unit_is_rejected_for_estimated(unit):
    with pytest.raises(ValidationError):
        Quantity(unit=unit, amount=1, status=QtyStatus.ESTIMATED, descriptor_original="thoda")


def test_piece_is_an_exact_unit():
    assert StandardUnit.PIECE == "piece"
    with pytest.raises(ValidationError):
        Quantity(
            unit=StandardUnit.PIECE,
            amount=2,
            status=QtyStatus.ESTIMATED,
            vague_unit=None,
            descriptor_original="do",
        )


def test_wire_format_is_camel_case_and_round_trips():
    q = Quantity.model_validate(
        {
            "amount": 1,
            "vagueUnit": "spoonful",
            "descriptorOriginal": "thoda sa",
            "status": "estimated",
            "evidenceIds": ["e-0011"],
            "clarificationId": None,
        }
    )
    dumped = q.model_dump(by_alias=True, mode="json")
    assert dumped["vagueUnit"] == "spoonful" and dumped["descriptorOriginal"] == "thoda sa"
    assert Quantity.model_validate(dumped) == q


def test_int_amount_is_accepted_as_float():
    assert (
        Quantity.model_validate(
            {"amount": 500, "unit": "g", "status": "observed", "evidenceIds": ["e-1"]}
        ).amount
        == 500.0
    )
