"""Evaluation labels, consent records and splits follow docs/EVALUATION.md §2–§3."""

import copy
from pathlib import Path

import pytest
import yaml

jsonschema = pytest.importorskip("jsonschema")

EVAL = Path(__file__).resolve().parents[2] / "eval"
SCHEMA = yaml.safe_load((EVAL / "labels" / "_schema.yaml").read_text(encoding="utf-8"))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)


def label_files(include_examples=True):
    return sorted(
        p
        for p in (EVAL / "labels").glob("*.yaml")
        if p.name != "_schema.yaml" and (include_examples or not p.name.startswith("_"))
    )


def load(p):
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def test_schema_is_valid():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("path", label_files(), ids=lambda p: p.name)
def test_label_matches_schema(path):
    errors = sorted(VALIDATOR.iter_errors(load(path)), key=str)
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)


@pytest.mark.parametrize("path", label_files(include_examples=False), ids=lambda p: p.name)
def test_real_label_has_matching_id_and_consent(path):
    label = load(path)
    assert label["videoId"] == path.stem
    assert (EVAL / "consent" / f"{path.stem}.yaml").is_file(), "label without a consent record"
    assert label["labeler"] != label["reviewer"], "a label must be reviewed by a second member"


def test_splits_are_disjoint_and_labelled():
    splits = load(EVAL / "splits.yaml")
    dev, test = set(splits["dev"]), set(splits["test"])
    assert not dev & test
    labelled = {p.stem for p in label_files(include_examples=False)}
    assert (dev | test) <= labelled


@pytest.mark.parametrize(
    "quantity",
    [
        {"amount": 1, "unit": "tbsp", "status": "estimated"},  # estimated with a standard unit
        {"amount": 500, "status": "observed"},  # observed without a unit
        {"amount": 2, "status": "unknown"},  # unknown with an amount
        {"amount": 1, "unit": "tsp", "status": "confirmed"},  # labels never confirm
        {"amount": 1, "unit": "g", "vagueUnit": "pinch", "status": "observed"},
    ],
)
def test_schema_rejects_invalid_quantities(quantity):
    label = copy.deepcopy(load(EVAL / "labels" / "_example.yaml"))
    label["ingredients"][0]["expectedQuantity"] = quantity
    assert list(VALIDATOR.iter_errors(label))
