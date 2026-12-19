"""``ClaimVerdicts`` (docs/MODEL_STRATEGY.md §3.4): the blind verifier's answer."""

from __future__ import annotations

from typing import Literal

from backend.app.pipeline.schemas.base import SchemaModel

VerdictKind = Literal["supported", "contradicted", "insufficient"]


class ClaimVerdict(SchemaModel):
    claim_ref: str  # "i-03.name", "i-03.quantity", "s-02.instruction", "s-02.checkpoint[0]"
    verdict: VerdictKind
    cited_evidence_ids: list[str]
    rationale: str  # short; kept in validation.json only


class ClaimVerdicts(SchemaModel):
    verdicts: list[ClaimVerdict]
