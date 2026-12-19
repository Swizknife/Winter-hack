"""What M2's contract and M4's worker rely on, and what the contract's types must not change
here."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.app.contracts.enums import StandardUnit
from backend.app.contracts.errors import ErrorCode
from backend.app.contracts.models import Frame
from backend.app.pipeline.context import StageError
from backend.app.pipeline.schemas.media import CoarseFrame
from backend.app.pipeline.validation.quantity import STANDARD_UNITS

ROOT = Path(__file__).resolve().parents[3]
FRAME = {
    "id": "f-012074",
    "s3_key": "k",
    "width": 1,
    "height": 1,
    "sampling": "coarse",
    "sharpness": None,
}


def test_a_stage_error_carries_the_contracts_code_which_the_worker_logs_by_value() -> None:
    error = StageError("invalid_media", False, "This video could not be read.")
    assert error.code is ErrorCode.INVALID_MEDIA and error.code.value == "invalid_media"
    with pytest.raises(ValueError):
        StageError("no_such_code", False, "x")


def test_every_standard_unit_of_the_contract_counts_as_exact() -> None:
    assert (
        {"g", "kg", "ml", "l", "tsp", "tbsp", "cup", "piece"} == STANDARD_UNITS == set(StandardUnit)
    )


def test_only_the_shared_frame_is_rounded_to_the_millisecond() -> None:
    exact = 12.073698
    assert Frame.model_validate({**FRAME, "t_s": exact}).t_s == 12.074
    assert CoarseFrame.model_validate({**FRAME, "t_s": exact, "phash": "0" * 16}).t_s == exact


def test_the_pipeline_is_only_imported_as_backend_app() -> None:
    """Two import names would load every module twice, and then ``except StageError`` misses."""
    for folder in ("backend/app/pipeline", "backend/eval", "backend/tests/pipeline"):
        for path in (ROOT / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"^\s*(?:from|import) app\b", text, re.M), path
