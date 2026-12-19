"""Names for two value lists that the contract's ``ValidationIssue`` (INTEGRATION_CONTRACT §5.5)
spells out inline.

The recipe models themselves come from ``backend.app.contracts.models``.
"""

from __future__ import annotations

from typing import Literal

IssueCode = Literal[
    "unknown_evidence_id",
    "unsupported_exact_quantity",
    "timestamp_out_of_range",
    "step_order",
    "contradiction",
    "unsupported_claim",
    "missing_evidence",
]
ResolvedBy = Literal["downgraded", "removed", "clarification", "repaired"]
