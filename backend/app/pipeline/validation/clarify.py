"""Clarifications (docs/AI_PIPELINE.md §2.9): which questions to ask the cook, worded by code from
templates.

Asked, and blocking (the job stays NEEDS_REVIEW until they are settled):
- an exact amount that had to be refused, and a spoon or handful of unknown size;
- evidence that contradicts itself;
- an ingredient that repeated looks at the video could not agree on, unless the cook named it;
- parts of the video that were not analyzed, and claims the verifier did not check: a partial result
  must not look
  whole.

Asked, not blocking: what the model suggested asking, and every unknown amount in a video without
any speech.

A question always points at something in the recipe and at real evidence (the contract requires
both). IDs ``c-01…``
are given in the order of the video.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from backend.app.contracts.enums import (
    ClarificationKind,
    ClarificationStatus,
    QtyStatus,
    StandardUnit,
)
from backend.app.contracts.models import (
    Clarification,
    ClarificationOption,
    ClarificationTarget,
    Quantity,
)
from backend.app.pipeline.speech.numerals import find_quantities
from backend.app.pipeline.validation.evidence import EvidenceIndex
from backend.app.pipeline.validation.quantity import ASK_SIZE
from backend.app.pipeline.validation.work import Work, WorkIngredient, WorkStep

MAX_OPTIONS = 5
_ONE = {
    "spoonful": "one spoonful",
    "handful": "one handful",
    "pinch": "one pinch",
    "katori": "one katori",
    "glass": "one glass",
    "ladle": "one ladle",
    "cup_unspecified": "one cup",
}
_MANY = {
    "spoonful": "spoonfuls",
    "handful": "handfuls",
    "pinch": "pinches",
    "katori": "katoris",
    "glass": "glasses",
    "ladle": "ladles",
    "cup_unspecified": "cups",
}
_SPOONS: tuple[tuple[StandardUnit, str], ...] = (
    (StandardUnit.TSP, "teaspoon"),
    (StandardUnit.TBSP, "tablespoon"),
)
OptionMaker = Callable[[str], list[ClarificationOption]]


def _no_options(clarification_id: str) -> list[ClarificationOption]:
    return []


@dataclass
class _Question:
    kind: ClarificationKind
    target_type: Literal["ingredient", "step"]
    target_id: str
    field: str
    question: str
    at_s: float
    evidence_ids: list[str]
    blocking: bool
    options: OptionMaker = _no_options
    allow_custom: bool = False
    allow_keep_approximate: bool = False
    allow_unknown: bool = True


def mmss(t: float) -> str:
    return f"{int(t) // 60:02d}:{int(t) % 60:02d}"


def measure(amount: float | None, vague_unit: str | None) -> str | None:
    """ "one spoonful", "2 spoonfuls", "a handful". None when there is no measure to name."""
    if vague_unit not in _MANY:
        return None
    if amount is None:
        return _ONE[vague_unit].replace("one ", "a ", 1)
    return _ONE[vague_unit] if amount == 1 else f"{amount:g} {_MANY[vague_unit]}"


def _added(q: Quantity) -> str:
    """How the cook put it: "a little", "2 spoonfuls of", "some"."""
    said = find_quantities(q.descriptor_original or "")
    if said and said[0].unit == "thoda_sa":
        return "a little"
    if said and (words := measure(said[0].amount, said[0].unit)) is not None:
        return f"{words} of"
    return "some"


def _name(item: WorkIngredient) -> str:
    return item.name[:1].lower() + item.name[1:]


def _quantity_question(
    item: WorkIngredient, index: EvidenceIndex, blocking: bool, spoons: bool
) -> _Question:
    q = item.quantity
    ids = q.evidence_ids or item.evidence_ids
    at = index.span(ids)[0]
    start = f"At {mmss(at)}, the cook added {_added(q)} {_name(item)}."
    estimated = q.status == "estimated"
    keep = measure(q.amount, q.vague_unit) or "approximate"
    leave = (
        f"should we leave it as {keep}" if estimated else "should we leave the amount as unknown"
    )
    if not spoons:
        return _Question(
            ClarificationKind.QUANTITY,
            "ingredient",
            item.id,
            "quantity",
            f"{start} How much was it, or {leave}?",
            at,
            ids,
            blocking,
            allow_custom=True,
            allow_keep_approximate=estimated,
            allow_unknown=not estimated,
        )
    n = q.amount or 1.0
    words = [(unit, name if n == 1 else f"{n:g} {name}s") for unit, name in _SPOONS]

    def options(clarification_id: str) -> list[ClarificationOption]:
        return [
            ClarificationOption(
                id=f"opt-{k}",
                label=label[:1].upper() + label[1:],
                quantity=Quantity(
                    amount=n,
                    unit=unit,
                    descriptor_original=q.descriptor_original,
                    status=QtyStatus.CONFIRMED,
                    evidence_ids=ids,
                    clarification_id=clarification_id,
                ),
            )
            for k, (unit, label) in enumerate(words, start=1)
        ]

    article = "a " if n == 1 else ""
    return _Question(
        ClarificationKind.QUANTITY,
        "ingredient",
        item.id,
        "quantity",
        f"{start} Was it {article}{words[0][1]}, {words[1][1]}, another amount, or {leave}?",
        at,
        ids,
        blocking,
        options,
        allow_custom=True,
        allow_keep_approximate=estimated,
        allow_unknown=not estimated,
    )


def _choices(labels: Sequence[str]) -> OptionMaker:
    unique = list(dict.fromkeys(labels))[:MAX_OPTIONS]
    return lambda clarification_id: [
        ClarificationOption(id=f"opt-{k}", label=label, quantity=None)
        for k, label in enumerate(unique, start=1)
    ]


def _or(labels: Sequence[str]) -> str:
    return ", ".join(
        [
            *(label.lower() for label in list(dict.fromkeys(labels))[:MAX_OPTIONS]),
            "or something else",
        ]
    )


def _title(index: EvidenceIndex, lexicon_id: str) -> str:
    entry = index.lexicon.get(lexicon_id)
    return (entry.en if entry else lexicon_id).capitalize()


def _contradictions(work: Work, index: EvidenceIndex) -> list[_Question]:
    out: list[_Question] = []
    for c in work.contradictions:
        item, step = work.ingredient(c.target_id), work.step(c.target_id)
        ids = index.known(c.evidence_ids)
        if c.field == "name" and item is not None:
            others = sorted({food for i in ids for food in index.names(i)} - {item.lexicon_id})
            labels = [item.name, *(_title(index, food) for food in others)]
            at = index.span(ids)[0]
            out.append(
                _Question(
                    ClarificationKind.INGREDIENT_IDENTITY,
                    "ingredient",
                    item.id,
                    "name",
                    f"At {mmss(at)}, what was said and what was shown do not agree. Was the "
                    f"ingredient {_or(labels)}?",
                    at,
                    ids,
                    True,
                    _choices(labels),
                    allow_custom=True,
                )
            )
        elif c.field == "instruction_en" and step is not None:
            at = index.span(ids)[0]
            out.append(
                _Question(
                    ClarificationKind.VISUAL_OBSERVATION
                    if index.visual(ids)
                    else ClarificationKind.MISSING_INFO,
                    "step",
                    step.id,
                    "instruction_en",
                    f"At {mmss(at)}, what was said and what was shown do not agree about this "
                    "step: "
                    f"“{step.instruction_en}” "
                    "Is it right?",
                    at,
                    ids,
                    True,
                )
            )
    return out


def _nearest_step(
    work: Work, index: EvidenceIndex, start_s: float, end_s: float
) -> WorkStep | None:
    def gap(s: WorkStep) -> tuple[float, float]:
        a, b = index.span(s.evidence_ids)
        return max(0.0, a - end_s, start_s - b), a

    return min(work.steps, key=gap, default=None)


def _identities(
    work: Work, index: EvidenceIndex, windows: Sequence[Mapping[str, Any]]
) -> list[_Question]:
    out: list[_Question] = []
    for w in windows:
        if w["status"] != "ambiguous" or not w["ambiguity"]:
            continue
        seen = w["ambiguity"]
        at = float(seen["atS"])
        options = {c["lexiconId"] for c in seen["candidates"] if c["lexiconId"]} | set(
            seen["alternatives"]
        )
        said = {
            food
            for u in index.utterances
            if u["id"] in w["utteranceIds"]
            for food in index.foods_said(u)
        }
        step = _nearest_step(work, index, at, at)
        if options & said or step is None:  # the cook named it, so there is nothing to ask
            continue
        labels = [
            _title(index, c["lexiconId"]) if c["lexiconId"] else str(c["label"]).capitalize()
            for c in seen["candidates"]
        ] + [_title(index, a) for a in seen["alternatives"]]
        out.append(
            _Question(
                ClarificationKind.INGREDIENT_IDENTITY,
                "step",
                step.id,
                "instruction_en",
                f"At {mmss(at)}, the video shows an ingredient we could not identify. Was it "
                f"{_or(labels)}?",
                at,
                step.evidence_ids,
                True,
                _choices(labels),
                allow_custom=True,
            )
        )
    return out


def _gaps(
    work: Work, index: EvidenceIndex, windows: Sequence[Mapping[str, Any]]
) -> list[_Question]:
    """One question for each stretch of the video that was not analyzed (neighbouring windows count
    as one)."""
    stretches: list[tuple[float, float]] = []
    previous = ""
    for w in sorted(windows, key=lambda w: float(w["startS"])):
        if w["status"] == "not_analyzed":
            if previous == "not_analyzed":
                stretches[-1] = (stretches[-1][0], float(w["endS"]))
            else:
                stretches.append((float(w["startS"]), float(w["endS"])))
        previous = str(w["status"])
    out: list[_Question] = []
    for start, end in stretches:
        step = _nearest_step(work, index, start, end)
        if step is not None:
            out.append(
                _Question(
                    ClarificationKind.MISSING_INFO,
                    "step",
                    step.id,
                    "instruction_en",
                    f"We could not analyze the video between {mmss(start)} and {mmss(end)}. Is "
                    "anything missing here?",
                    start,
                    step.evidence_ids,
                    True,
                )
            )
    return out


def _unchecked(work: Work, index: EvidenceIndex) -> list[_Question]:
    if not work.unverified or not work.steps:
        return []
    targets = {r.partition(".")[0] for r in work.unverified}
    step = next(
        (s for s in work.steps if s.id in targets or targets & set(s.ingredient_ids)), work.steps[0]
    )
    at = index.span(step.evidence_ids)[0]
    return [
        _Question(
            ClarificationKind.MISSING_INFO,
            "step",
            step.id,
            "instruction_en",
            "Part of this recipe could not be double-checked automatically, starting at "
            f"{mmss(at)}. "
            "Does it look right?",
            at,
            step.evidence_ids,
            True,
        )
    ]


def _about(
    item: WorkIngredient, work: Work, index: EvidenceIndex, seeds: set[tuple[str, str]]
) -> list[_Question]:
    q = item.quantity
    out: list[_Question] = []
    if item.ask_amount:
        out.append(
            _quantity_question(item, index, True, q.vague_unit in ASK_SIZE or item.spoon_claimed)
        )
    elif q.status in ("estimated", "unknown") and (item.id, "quantity") in seeds:
        out.append(_quantity_question(item, index, False, q.vague_unit in ASK_SIZE))
    elif q.status == "unknown" and not index.utterances:
        at = index.span(item.evidence_ids)[0]
        out.append(
            _Question(
                ClarificationKind.MISSING_INFO,
                "ingredient",
                item.id,
                "quantity",
                f"At {mmss(at)}, the video shows {_name(item)}, but nobody says how much. How "
                "much was it?",
                at,
                item.evidence_ids,
                False,
                allow_custom=True,
            )
        )
    disputed = any(c.target_id == item.id and c.field == "name" for c in work.contradictions)
    if (item.id, "ingredient_identity") in seeds and not disputed:
        at = index.span(item.evidence_ids)[0]
        out.append(
            _Question(
                ClarificationKind.INGREDIENT_IDENTITY,
                "ingredient",
                item.id,
                "name",
                f"At {mmss(at)}, is this ingredient {_name(item)}?",
                at,
                item.evidence_ids,
                False,
                allow_custom=True,
            )
        )
    return out


def build_clarifications(
    work: Work,
    index: EvidenceIndex,
    windows: Sequence[Mapping[str, Any]],
    seeds: Sequence[tuple[str, str]],
) -> list[Clarification]:
    """Also writes each question's ID into the quantity it is about. ``seeds``: (ingredient id,
    kind)."""
    questions = [q for item in work.ingredients for q in _about(item, work, index, set(seeds))]
    questions += [
        *_contradictions(work, index),
        *_identities(work, index, windows),
        *_gaps(work, index, windows),
        *_unchecked(work, index),
    ]
    out: list[Clarification] = []
    for n, x in enumerate(
        sorted(questions, key=lambda x: (x.at_s, x.target_id, x.field, x.question)), start=1
    ):
        cid = f"c-{n:02d}"
        out.append(
            Clarification(
                id=cid,
                kind=x.kind,
                target=ClarificationTarget(type=x.target_type, id=x.target_id, field=x.field),
                question=x.question,
                at_s=round(x.at_s, 3),
                evidence_ids=x.evidence_ids,
                options=x.options(cid),
                allow_custom=x.allow_custom,
                allow_keep_approximate=x.allow_keep_approximate,
                allow_unknown=x.allow_unknown,
                blocking=x.blocking,
                status=ClarificationStatus.OPEN,
                answer=None,
            )
        )
        item = work.ingredient(x.target_id)
        if item is not None and x.field == "quantity":
            item.quantity = item.quantity.model_copy(update={"clarification_id": cid})
    return out
