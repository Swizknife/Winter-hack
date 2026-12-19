"""Quantity semantics (INTEGRATION_CONTRACT §5.4; AI_PIPELINE §2.9): the strongest quantity the
evidence supports.

An exact amount survives only when the cook said it, or a label shows it, for that ingredient. The
number and the unit are then taken from numerals.py, not from the model. Anything else is the best
approximate amount: a vague measure that was said ("do chammach"), else one that was shown (a spoon)
with the cook's own words ("थोड़ा सा"), else ``unknown``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.app.contracts.enums import QtyStatus, StandardUnit
from backend.app.contracts.models import Quantity
from backend.app.pipeline.schemas.draft import DraftQuantity
from backend.app.pipeline.validation.evidence import EvidenceIndex, SpokenAmount, same_amount

STANDARD_UNITS = frozenset(StandardUnit)
DESCRIPTOR_UNITS = frozenset({"thoda_sa", "as_needed"})
CONTAINERS = frozenset(
    {"spoonful", "handful", "pinch", "katori", "glass", "cup_unspecified", "ladle"}
)
ASK_SIZE = frozenset({"spoonful", "handful"})  # §2.9: "Ambiguous spoon/handful size"
_VAGUE_OF: dict[str, str] = {"tsp": "spoonful", "tbsp": "spoonful", "cup": "cup_unspecified"}
_SEEN_AS: dict[str, re.Pattern[str]] = {
    "spoonful": re.compile(r"\b(?:tea|table)?spoon(?:s|fuls?)?\b", re.I),
    "handful": re.compile(r"\bhandfuls?\b", re.I),
    "pinch": re.compile(r"\bpinch(?:es)?\b", re.I),
    "katori": re.compile(r"\b(?:katoris?|bowls?)\b", re.I),
    "glass": re.compile(r"\bglass(?:es)?\b", re.I),
    "cup_unspecified": re.compile(r"\bcups?\b", re.I),
    "ladle": re.compile(r"\bladles?\b", re.I),
}


@dataclass(frozen=True)
class Checked:
    quantity: Quantity
    exact_refused: bool  # the draft gave an exact amount that nothing supports
    weakened: bool  # any other claim in it that did not survive


def _exact(q: DraftQuantity, said: list[SpokenAmount]) -> SpokenAmount | None:
    """The spoken amount that equals the draft's. A spoken range ("400-500 gram") is not an exact
    amount."""
    for s in said:
        m = s.mention
        if (
            q.amount is not None
            and m.amount is not None
            and m.amount_max is None
            and (m.unit in STANDARD_UNITS or m.unit is None)
            and same_amount(q.amount, q.unit, m.amount, m.unit)
        ):
            return s
    return None


def check_quantity(
    q: DraftQuantity,
    evidence_ids: list[str],
    lexicon_id: str | None,
    name_original: str | None,
    index: EvidenceIndex,
) -> Checked:
    cited = index.known(q.evidence_ids) or index.known(evidence_ids)
    said = index.spoken([*cited, *evidence_ids], lexicon_id, name_original)
    claims_exact = q.amount is not None and (q.unit is not None or q.status == "observed")
    if claims_exact and (hit := _exact(q, said)) is not None and hit.mention.amount is not None:
        unit = hit.mention.unit or "piece"
        return Checked(
            Quantity.model_validate(
                {
                    "amount": hit.mention.amount,
                    "unit": unit,
                    "descriptor_original": hit.mention.span,
                    "status": "observed",
                    "evidence_ids": sorted({*cited, hit.evidence_id}),
                }
            ),
            False,
            False,
        )
    best = estimate(q, cited, said, index)
    if q.status == "unknown":  # nothing is claimed; what was said is still worth keeping
        return Checked(best, False, False)
    same_unit = best.vague_unit == q.vague_unit or (
        q.vague_unit not in CONTAINERS and best.vague_unit not in CONTAINERS
    )
    same = best.status == "estimated" and best.amount == q.amount and same_unit
    return Checked(best, claims_exact or q.unit is not None, not same)


def estimate(
    q: DraftQuantity | Quantity, cited: list[str], said: list[SpokenAmount], index: EvidenceIndex
) -> Quantity:
    """The best approximate amount, never a standard unit."""
    for s in said:  # "do chammach": said, size unknown
        if s.mention.unit in CONTAINERS:
            m = s.mention
            return Quantity(
                amount=m.amount if m.amount_max is None else None,
                vague_unit=m.unit,
                descriptor_original=m.span,
                status=QtyStatus.ESTIMATED,
                evidence_ids=sorted({*cited, s.evidence_id}),
            )
    words = next((s for s in said if s.mention.unit in DESCRIPTOR_UNITS), None) or next(
        (s for s in said if s.mention.unit in STANDARD_UNITS), None
    )
    ids = sorted({*cited, words.evidence_id}) if words else cited
    descriptor = words.mention.span if words else None
    wanted = q.vague_unit if q.vague_unit in CONTAINERS else _VAGUE_OF.get(q.unit or "")
    if wanted is not None and seen_measure(wanted, cited, index):  # a spoon is in the picture
        return Quantity(
            amount=q.amount,
            vague_unit=wanted,
            descriptor_original=descriptor,
            status=QtyStatus.ESTIMATED,
            evidence_ids=ids,
        )
    if words is not None:
        vague = words.mention.unit if words.mention.unit in DESCRIPTOR_UNITS else None
        return Quantity(
            vague_unit=vague,
            descriptor_original=descriptor,
            status=QtyStatus.ESTIMATED,
            evidence_ids=ids,
        )
    return Quantity(status=QtyStatus.UNKNOWN, evidence_ids=cited)


def seen_measure(vague_unit: str, ids: list[str], index: EvidenceIndex) -> bool:
    pattern = _SEEN_AS[vague_unit]
    return any(
        pattern.search(f"{o['label']}. {o['description']}")
        for i in index.visual(ids)
        for o in index.observations_of(i)
    )
