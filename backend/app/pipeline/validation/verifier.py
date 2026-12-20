"""The blind verifier (docs/AI_PIPELINE.md §2.9 steps 2-3): a fresh model call judges each claim on
its own evidence.

It never sees the recipe, the draft or the other claims' evidence. Its verdicts only ever make the
recipe more careful: nothing is added or made exact because the verifier agreed.

- ``insufficient``: an ingredient or a checkpoint is removed, a quantity is weakened, a step is
  removed. What a picture shows stays: a visual-only ingredient, or a visual-only step, which then
  says only what the picture shows.
- ``contradicted``: the claim stays visible but is no longer exact, and the cook is asked
  (blocking).
- No verdict (the call limit, a refusal, a missing answer): the claim is ``unverified`` and the cook
  is asked to check.

With ESCALATION_ENABLED, the claims that failed are judged once more by the stronger model, just as
blindly, and its verdict replaces the first one. If it gives none, the first one stands.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from backend.app.contracts.enums import QtyStatus
from backend.app.contracts.models import Quantity
from backend.app.pipeline.agents.calls import ask
from backend.app.pipeline.agents.ports import ModelRefused, TextModel
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.context import CallBudget, StageCancelled, StageError
from backend.app.pipeline.prompts import evidence_json, load_prompt
from backend.app.pipeline.schemas.recipe import IssueCode
from backend.app.pipeline.schemas.verdicts import ClaimVerdict, ClaimVerdicts, VerdictKind
from backend.app.pipeline.usage import ESCALATION
from backend.app.pipeline.validation.evidence import EvidenceIndex
from backend.app.pipeline.validation.quantity import ASK_SIZE, estimate
from backend.app.pipeline.validation.rules import rewrite
from backend.app.pipeline.validation.work import Contradiction, Issue, Work

ROLE = "verifier"  # TextModel role → VERIFIER_MODEL_ID
ESCALATION_ROLE = ROLE + ESCALATION  # ESCALATION_MODEL_ID
ESCALATION_EFFORT = "high"
DEFAULT_EFFORT = "high"  # MODEL_EFFORT_VERIFIER
MAX_CLAIMS_PER_CALL = 60
_WORST: dict[VerdictKind, int] = {"supported": 0, "insufficient": 1, "contradicted": 2}
_VAGUE = {
    "cup_unspecified": "cup of unknown size",
    "thoda_sa": "a little",
    "as_needed": "as needed",
}


@dataclass(frozen=True)
class Claim:
    ref: str
    text: str
    evidence_ids: list[str]


def amount_words(q: Quantity) -> str:
    """ "500 g", "about 1 spoonful", "only “थोड़ा सा”", for the verifier."""
    if q.status == "observed":
        return f"exactly {q.amount:g} {q.unit}"
    unit = _VAGUE.get(q.vague_unit or "", q.vague_unit or "")
    words = f"about {q.amount:g} {unit}" if q.amount is not None else unit or "not exact"
    return (
        f"{words} (the cook's words: “{q.descriptor_original}”)" if q.descriptor_original else words
    )


def claims_in(work: Work) -> list[Claim]:
    out: list[Claim] = []
    for i in work.ingredients:
        out.append(Claim(f"{i.id}.name", f"{i.name} is used as an ingredient.", i.evidence_ids))
        if i.quantity.status in ("observed", "estimated"):
            out.append(
                Claim(
                    f"{i.id}.quantity",
                    f"The amount of {i.name} is {amount_words(i.quantity)}.",
                    i.quantity.evidence_ids or i.evidence_ids,
                )
            )
    for s in work.steps:
        time = f" The cook said how long: “{s.stated_duration}”." if s.stated_duration else ""
        out.append(
            Claim(
                f"{s.id}.instruction",
                f"The cook does this: {s.instruction_en}{time}",
                s.evidence_ids,
            )
        )
        out += [
            Claim(f"{s.id}.checkpoint[{n}]", f"This can be seen: {c.description}", c.evidence_ids)
            for n, c in s.checkpoints.items()
        ]
    return out


def verify(
    claims: Sequence[Claim],
    index: EvidenceIndex,
    text_model: TextModel,
    budget: CallBudget,
    *,
    effort: str,
    failed: str,
    per_call: int = MAX_CLAIMS_PER_CALL,
    escalate: bool = False,
    answers: SavedAnswers | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> dict[str, ClaimVerdict]:
    """One verdict per claim that got one. The worst wins when the model answers a claim twice."""

    def judged(some: Sequence[Claim], role: str, effort: str) -> dict[str, ClaimVerdict]:
        return _judge(
            some,
            index,
            text_model,
            budget,
            role=role,
            effort=effort,
            failed=failed,
            per_call=per_call,
            answers=answers,
            cancelled=cancelled,
        )

    found = judged(claims, ROLE, effort)
    if escalate:
        failed_claims = [c for c in claims if c.ref in found and not _passed(found[c.ref])]
        found |= judged(failed_claims, ESCALATION_ROLE, ESCALATION_EFFORT)
    return found


def _passed(verdict: ClaimVerdict) -> bool:
    return verdict.verdict == "supported"


def _judge(
    claims: Sequence[Claim],
    index: EvidenceIndex,
    text_model: TextModel,
    budget: CallBudget,
    *,
    role: str,
    effort: str,
    failed: str,
    per_call: int,
    answers: SavedAnswers | None,
    cancelled: Callable[[], bool],
) -> dict[str, ClaimVerdict]:
    found: dict[str, ClaimVerdict] = {}
    for start in range(0, len(claims), per_call):
        if cancelled():
            raise StageCancelled()
        chunk = claims[start : start + per_call]
        payload: dict[str, Any] = {
            "claims": [
                {
                    "claimRef": c.ref,
                    "claim": c.text,
                    "evidence": [index.brief(i) for i in c.evidence_ids],
                }
                for c in chunk
            ]
        }
        system, user = load_prompt("verify").render(evidence=evidence_json(payload))
        try:
            answer = ask(
                text_model,
                budget,
                role=role,
                system=system,
                user=user,
                schema=ClaimVerdicts,
                effort=effort,
                failed=failed,
                answers=answers,
            )
        except ModelRefused:
            continue
        except StageError:
            if role != ROLE:
                continue  # the first verdicts are there, so the extra look may fail
            raise
        if answer is None:
            break
        given = {c.ref: set(c.evidence_ids) for c in chunk}
        for v in answer.verdicts:
            if v.claim_ref not in given:
                continue
            before = found.get(v.claim_ref)
            if before is None or _WORST[v.verdict] > _WORST[before.verdict]:
                found[v.claim_ref] = v.model_copy(
                    update={
                        "cited_evidence_ids": sorted(set(v.cited_evidence_ids) & given[v.claim_ref])
                    }
                )
    return found


def apply_verdicts(
    work: Work, claims: Sequence[Claim], verdicts: dict[str, ClaimVerdict], index: EvidenceIndex
) -> None:
    for claim in claims:
        verdict = verdicts.get(claim.ref)
        if verdict is None:
            work.unverified.add(claim.ref)
            continue
        if verdict.verdict == "supported":
            continue
        target, _, part = claim.ref.partition(".")
        against = verdict.verdict == "contradicted"
        if part == "name":
            _ingredient(work, target, claim, against, index)
        elif part == "quantity":
            _quantity(work, target, claim, against, index)
        elif part == "instruction":
            _instruction(work, target, claim, against, index)
        elif (step := work.step(target)) is not None:
            step.checkpoints.pop(int(part[len("checkpoint[") : -1]), None)
            work.affected.add(claim.ref)
            work.issues.append(
                Issue(
                    "contradiction" if against else "unsupported_claim",
                    claim.ref,
                    "The frame does not clearly show this. Removed.",
                    "removed",
                )
            )
    work.unverified = {r for r in work.unverified if _still_there(work, r)}


def _still_there(work: Work, ref: str) -> bool:
    target = ref.partition(".")[0]
    return work.ingredient(target) is not None or work.step(target) is not None


def _ingredient(work: Work, target: str, claim: Claim, against: bool, index: EvidenceIndex) -> None:
    item = work.ingredient(target)
    if item is None:
        return
    work.affected.add(claim.ref)
    if against:
        work.contradictions.append(Contradiction(target, "name", claim.evidence_ids))
        work.issues.append(
            Issue(
                "contradiction",
                target,
                f"The evidence does not agree about {item.name.lower()}. Kept",
                "clarification",
                asked=target,
            )
        )
        return
    shown = (
        [i for i in index.visual(item.evidence_ids) if item.lexicon_id in index.names(i)]
        if item.lexicon_id
        else []
    )
    if shown and not index.speech(item.evidence_ids):
        work.issues.append(
            Issue(
                "unsupported_claim",
                target,
                "Only a picture supports this ingredient. Kept as seen, not as said.",
                "downgraded",
            )
        )
        return
    work.remove_ingredient(target)
    work.issues.append(
        Issue(
            "unsupported_claim",
            target,
            f"The evidence is not enough to say that {item.name.lower()} is used. Removed.",
            "removed",
        )
    )


def _quantity(work: Work, target: str, claim: Claim, against: bool, index: EvidenceIndex) -> None:
    item = work.ingredient(target)
    if item is None:
        return
    work.affected.add(claim.ref)
    before, cited = item.quantity, item.quantity.evidence_ids or item.evidence_ids
    said = index.spoken(cited, item.lexicon_id, item.name_original)
    if before.status == "observed":
        item.quantity = estimate(before, cited, said, index)
    elif (
        before.descriptor_original and before.amount is not None
    ):  # keep the cook's words, not the count
        item.quantity = before.model_copy(update={"amount": None})
    else:
        item.quantity = Quantity(status=QtyStatus.UNKNOWN, evidence_ids=cited)
    item.ask_amount = against or before.status == "observed" or item.quantity.vague_unit in ASK_SIZE
    code: IssueCode = "contradiction" if against else "unsupported_claim"
    if against:
        work.contradictions.append(Contradiction(target, "quantity", cited))
    work.issues.append(
        Issue(
            code,
            claim.ref,
            f"The evidence {'does not agree on' if against else 'is not enough for'} the "
            f"amount of {item.name.lower()}. Downgraded",
            "clarification" if item.ask_amount else "downgraded",
            asked=target if item.ask_amount else None,
        )
    )


def _instruction(
    work: Work, target: str, claim: Claim, against: bool, index: EvidenceIndex
) -> None:
    step = work.step(target)
    if step is None:
        return
    work.affected.add(claim.ref)
    if against:
        work.contradictions.append(Contradiction(target, "instruction_en", step.evidence_ids))
        work.issues.append(
            Issue(
                "contradiction",
                target,
                "What was said and what was shown do not agree here. Kept",
                "clarification",
                asked=target,
            )
        )
        return
    if (
        index.visual(step.evidence_ids)
        and not index.speech(step.evidence_ids)
        and rewrite(step, work, index)
    ):
        return
    work.steps = [s for s in work.steps if s.id != target]
    work.issues.append(
        Issue(
            "unsupported_claim",
            target,
            "The evidence is not enough for this step. Removed.",
            "removed",
        )
    )
