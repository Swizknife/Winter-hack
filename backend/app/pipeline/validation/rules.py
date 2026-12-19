"""Deterministic rules (docs/AI_PIPELINE.md §2.9 step 1): what code can decide without a model.

- A claim must cite evidence that exists and lies inside the video; one with none left is removed.
- An ingredient must be named by something it cites. Speech that happens at the same time but names
  other things is not evidence for it, so milk poured during "add the sugar" stays ``visual`` and is
  never presented as spoken (§0 rule 5).
- Quantities follow validation/quantity.py.
- The cook's words (``instructionOriginal``, ``nameOriginal``, ``titleOriginal``,
  ``statedDuration``) must be exact
  quotes; a paraphrase is replaced by the real words.
- An instruction may not bring in an amount, a time, a temperature or an ingredient that its
  evidence does not have. Such a sentence is replaced by what was said (the translation) or shown
  (the description), never patched.
- A checkpoint needs evidence that shows its frame.

Everything removed, weakened or rewritten is recorded as an issue and counts towards the repair
threshold.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from backend.app.contracts.models import Quantity, VisualCheckpoint
from backend.app.pipeline.lexicon.loader import Lexicon
from backend.app.pipeline.schemas.draft import (
    DraftQuantity,
    NumberedDraft,
    NumberedIngredient,
    NumberedStep,
)
from backend.app.pipeline.speech.numerals import QuantityMention, find_quantities
from backend.app.pipeline.validation.evidence import (
    EvidenceIndex,
    addresses_software,
    foods_in,
    owners,
    same_amount,
)
from backend.app.pipeline.validation.quantity import ASK_SIZE, STANDARD_UNITS, check_quantity
from backend.app.pipeline.validation.work import Issue, Work, WorkIngredient, WorkStep

QUOTE_JOIN = " … "
UNTITLED = "Untitled recipe"
_SECONDS = {"second": 1.0, "minute": 60.0, "hour": 3600.0}
_ALWAYS_ALLOWED = frozenset({"water", "ice"})  # "until the water dries up": judged by the verifier


def claims_of(draft: NumberedDraft) -> set[str]:
    refs = {f"{i.id}.name" for i in draft.ingredients}
    refs |= {f"{i.id}.quantity" for i in draft.ingredients if i.quantity.status != "unknown"}
    refs |= {f"{s.id}.instruction" for s in draft.steps}
    return refs | {
        f"{s.id}.checkpoint[{n}]" for s in draft.steps for n in range(len(s.visual_checkpoints))
    }


def apply_rules(
    draft: NumberedDraft, index: EvidenceIndex, duration_s: float | None = None
) -> Work:
    work = Work(
        title="", title_original=None, description=None, servings=None, claims=claims_of(draft)
    )
    work.issues = [
        Issue(i.code, i.target_ref, i.message, i.resolved_by or "removed") for i in draft.issues
    ]
    late = {
        i
        for i, e in index.items.items()
        if duration_s is not None and float(e["endS"]) > duration_s + 1.0
    }

    def inside(ids: Iterable[str], target: str) -> list[str]:
        cited = index.known(ids)
        if late & set(cited):
            work.issues.append(
                Issue(
                    "timestamp_out_of_range",
                    target,
                    "Some evidence lies after the end of the video. Removed.",
                    "removed",
                )
            )
        return [i for i in cited if i not in late]

    for g in draft.ingredients:
        _ingredient(g, inside(g.evidence_ids, g.id), work, index)
    for s in draft.steps:
        _step(s, inside(s.evidence_ids, s.id), work, index)

    named = {food for i in index.items for food in index.names(i)}
    spoken = [t for u in index.utterances for t in index.spoken_texts(u)]
    every = list(index.items)
    title = draft.title.strip()
    ok = (
        bool(title)
        and _foods(title, index.lexicon) <= named
        and _numbers_hold(title, every, [], work, index)
    )
    work.title = title if ok else UNTITLED
    quote = (draft.title_original or "").strip()
    work.title_original = quote if quote and any(quote in t for t in spoken) else None
    text = (draft.description or "").strip()
    kept = {i.lexicon_id for i in work.ingredients if i.lexicon_id}
    if (
        text
        and _foods(text, index.lexicon) <= kept | _ALWAYS_ALLOWED
        and _numbers_hold(text, every, work.ingredients, work, index)
    ):
        work.description = text
    work.servings = _servings(draft, index)
    return work


# --- ingredients ---------------------------------------------------------------------------------


def _ingredient(g: NumberedIngredient, ids: list[str], work: Work, index: EvidenceIndex) -> None:
    name = g.name.strip()
    lexicon_id = g.lexicon_id if g.lexicon_id in index.lexicon else None
    if (
        lexicon_id is None
        and (entry := index.lexicon.lookup(name)) is not None
        and entry.category != "unit"
    ):
        lexicon_id = entry.id
    about = (
        [i for i in ids if index.mentions_food(i, lexicon_id, g.name_original)]
        if lexicon_id
        else ids
    )
    if not about or not (name or lexicon_id):
        work.issues.append(
            Issue(
                "unsupported_claim" if ids else "missing_evidence",
                g.id,
                f"Nothing that was said or shown supports {_lower(name) or 'this'} as an "
                "ingredient. Removed.",
                "removed",
            )
        )
        work.affected |= {f"{g.id}.name", f"{g.id}.quantity"}
        return
    other = [i for i in index.speech(ids) if i not in about]
    if other:
        work.issues.append(
            Issue(
                "unsupported_claim",
                g.id,
                f"The cook was talking about something else at that moment, "
                f"not {_lower(name)}. That speech no longer counts for it.",
                "removed",
            )
        )
    kept = [i for i in ids if i not in other]
    if not name and lexicon_id is not None:
        name = index.lexicon.get(lexicon_id).en  # type: ignore[union-attr]
    original = _name_said(g.name_original, lexicon_id, kept, index)
    checked = check_quantity(g.quantity, kept, lexicon_id, original, index)
    item = WorkIngredient(g.id, g.ref, name, original, lexicon_id, checked.quantity, kept)
    item.ask_amount = checked.exact_refused or checked.quantity.vague_unit in ASK_SIZE
    item.spoon_claimed = checked.exact_refused and g.quantity.unit in ("tsp", "tbsp")
    if checked.exact_refused:
        work.issues.append(
            Issue(
                "unsupported_exact_quantity",
                f"{g.id}.quantity",
                f"The draft gave {_lower(name)} as {_exact_words(g.quantity)}, but no speech "
                "or label evidence "
                "contains that "
                f"measurement. Downgraded to {_approximate(checked.quantity)}",
                "clarification",
                asked=g.id,
            )
        )
    elif checked.weakened:
        work.issues.append(
            Issue(
                "unsupported_claim",
                f"{g.id}.quantity",
                f"The draft's approximate amount of {_lower(name)} is not what was said or "
                "shown. Changed "
                f"to {_approximate(checked.quantity)}.",
                "downgraded",
            )
        )
    if checked.exact_refused or checked.weakened:
        work.affected.add(f"{g.id}.quantity")
    work.ingredients.append(item)


def _name_said(
    name: str | None, lexicon_id: str | None, ids: Collection[str], index: EvidenceIndex
) -> str | None:
    texts = [t for i in index.speech(ids) for t in index.spoken_texts(index.utterance_of(i))]
    if name and name.strip() and any(name.strip() in t for t in texts):
        return name.strip()
    for t in texts:
        for start, end, food in foods_in(t, index.lexicon):
            if food == lexicon_id:
                return t[start:end]
    return None


def _lower(name: str) -> str:
    return name[:1].lower() + name[1:]


def _number(x: float) -> str:
    return f"{x:g}"


def _exact_words(q: DraftQuantity) -> str:
    return (
        " ".join(p for p in (_number(q.amount) if q.amount is not None else "", q.unit or "") if p)
        or "an exact amount"
    )


def _approximate(q: Quantity) -> str:
    if q.status != "estimated":
        return "an unknown amount"
    if q.vague_unit in ("spoonful", "handful", "pinch") and q.amount == 1:
        return f"an estimated {q.vague_unit}"
    return "an approximate amount"


# --- steps ---------------------------------------------------------------------------------------


def _step(s: NumberedStep, ids: list[str], work: Work, index: EvidenceIndex) -> None:
    ref = f"{s.id}.instruction"
    ingredients = [i for i in (work.ingredient(x) for x in s.ingredient_ids) if i is not None]
    ids = _without_unrelated_speech(s.id, ids, ingredients, work, index)
    item = WorkStep(s.id, s.instruction_en.strip(), None, ids, [i.id for i in ingredients], None)
    if not ids:
        work.issues.append(
            Issue(
                "missing_evidence",
                s.id,
                "Nothing that was said or shown supports this step. Removed.",
                "removed",
            )
        )
        work.affected |= {
            ref,
            *(f"{s.id}.checkpoint[{n}]" for n in range(len(s.visual_checkpoints))),
        }
        return
    if not item.instruction_en or not instruction_holds(item.instruction_en, item, work, index):
        if not rewrite(item, work, index):
            work.affected.add(ref)
            work.issues.append(
                Issue(
                    "unsupported_claim",
                    s.id,
                    "The step's wording is not supported by its evidence. Removed.",
                    "removed",
                )
            )
            return
    item.instruction_original = _quote(s, ids, work, index)
    item.stated_duration = _duration(s, ids, work, index)
    for n, c in enumerate(s.visual_checkpoints):
        claim = f"{s.id}.checkpoint[{n}]"
        frame = index.frames.get(c.frame_id)
        shown = [
            i for i in index.visual([*c.evidence_ids, *ids]) if index.shows_frame(i, c.frame_id)
        ]
        text = c.description.strip()
        probe = WorkStep(s.id, text, None, shown, item.ingredient_ids, None)
        if (
            frame is None
            or not shown
            or not text
            or not instruction_holds(text, probe, work, index)
        ):
            work.affected.add(claim)
            work.issues.append(
                Issue(
                    "missing_evidence" if frame is None or not shown else "unsupported_claim",
                    claim,
                    "No frame shows this checkpoint as written. Removed.",
                    "removed",
                )
            )
            continue
        item.checkpoints[n] = VisualCheckpoint(
            description=text,
            frame_id=c.frame_id,
            t_s=round(float(frame["tS"]), 3),
            evidence_ids=shown,
        )
        item.evidence_ids = index.known([*item.evidence_ids, *shown])
    work.steps.append(item)


def _without_unrelated_speech(
    step_id: str,
    ids: list[str],
    ingredients: list[WorkIngredient],
    work: Work,
    index: EvidenceIndex,
) -> list[str]:
    """Speech about other ingredients, cited for a step whose ingredients were only ever shown, is
    dropped."""
    if (
        not ingredients
        or not index.visual(ids)
        or any(index.speech(i.evidence_ids) for i in ingredients)
    ):
        return ids
    own = {i.lexicon_id for i in ingredients}
    other = [i for i in index.speech(ids) if index.names(i) and not index.names(i) & own]
    if other:
        work.issues.append(
            Issue(
                "unsupported_claim",
                step_id,
                "The cook was talking about something else during this step. That speech no "
                "longer counts for it.",
                "removed",
            )
        )
    return [i for i in ids if i not in other]


def _quote(s: NumberedStep, ids: list[str], work: Work, index: EvidenceIndex) -> str | None:
    said = [index.spoken_texts(index.utterance_of(i)) for i in index.speech(ids)]
    if not said:
        return None
    parts = [p.strip() for p in (s.instruction_original or "").split("…") if p.strip()]
    if parts and all(any(p in t for texts in said for t in texts) for p in parts):
        return QUOTE_JOIN.join(parts)
    if parts:
        work.issues.append(
            Issue(
                "unsupported_claim",
                f"{s.id}.instruction_original",
                "The quoted words are not what the cook said. Replaced with the cook's own words.",
                "repaired",
            )
        )
    return QUOTE_JOIN.join(texts[0] for texts in said)


def _duration(s: NumberedStep, ids: list[str], work: Work, index: EvidenceIndex) -> str | None:
    wanted = (s.stated_duration or "").strip()
    if not wanted:
        return None
    asked = [q for q in find_quantities(wanted) if q.kind == "time"]
    said = [q for q in index.numbers_said(ids) if q.kind == "time"]
    hit = next((q for q in said if any(_same_time(q, a) for a in asked)), None)
    if hit is None:
        work.issues.append(
            Issue(
                "unsupported_claim",
                f"{s.id}.stated_duration",
                "The cook did not say this time. Removed.",
                "removed",
            )
        )
    return None if hit is None else hit.span


def _servings(draft: NumberedDraft, index: EvidenceIndex) -> str | None:
    text = (draft.servings or "").strip()
    numbers = [q for q in find_quantities(text) if q.amount is not None]
    said = index.numbers_said(draft.servings_evidence_ids)
    if not text or not numbers:
        return None
    return (
        text
        if all(
            any(
                n.amount == q.amount
                and n.amount_max == q.amount_max
                and q.kind != "time"
                and q.unit in (None, "piece")
                for q in said
            )
            for n in numbers
        )
        else None
    )


# --- instructions --------------------------------------------------------------------------------


def _foods(text: str, lexicon: Lexicon) -> set[str]:
    return {food for _, _, food in foods_in(text, lexicon)}


def _same_time(a: QuantityMention, b: QuantityMention) -> bool:
    if a.amount is None or b.amount is None:
        return False
    k_a, k_b = _SECONDS[a.unit or "minute"], _SECONDS[b.unit or "minute"]
    return (
        abs(a.amount * k_a - b.amount * k_b) < 1e-6
        and abs((a.amount_max or a.amount) * k_a - (b.amount_max or b.amount) * k_b) < 1e-6
    )


def _numbers_hold(
    text: str, ids: list[str], ingredients: list[WorkIngredient], work: Work, index: EvidenceIndex
) -> bool:
    """Every number in ``text`` was said (for that ingredient, when it is an amount) or is in the
    checked recipe."""
    foods = foods_in(text, index.lexicon)
    amounts = find_quantities(text)
    leads = bool(amounts and foods) and amounts[0].start < foods[0][0]
    said = index.numbers_said(ids)
    for q in amounts:
        if q.amount is None:
            continue
        if q.kind == "time":
            if not any(s.kind == "time" and _same_time(q, s) for s in said):
                return False
            continue
        if q.unit is None and not any(c.isdigit() for c in q.span):
            continue  # "one by one", "the other one"
        food = owners(q, foods, leads)
        about = [i for i in work.ingredients if i.lexicon_id == food] if food else ingredients
        if any(
            i.quantity.amount == q.amount
            and q.amount_max is None
            and (
                i.quantity.unit == (q.unit or "piece")
                or (q.unit and i.quantity.vague_unit == q.unit)
            )
            for i in about
        ):
            continue
        if q.unit in STANDARD_UNITS or q.unit is None:
            lexicon_ids: set[str | None] = {food} if food else {i.lexicon_id for i in ingredients}
            owned = [a.mention for lex in lexicon_ids for a in index.spoken(ids, lex, None)]
            pool = owned or ([] if food or ingredients else said)
            if q.unit is None:
                pool = [*pool, *(s for s in said if s.kind == "time" or s.unit is None)]
            if any(
                m.amount is not None
                and m.amount_max == q.amount_max
                and (
                    same_amount(m.amount, m.unit, q.amount, q.unit)
                    or (q.unit is None and m.amount == q.amount)
                )
                for m in pool
            ):
                continue
            return False
        if not any(m.unit == q.unit and m.amount == q.amount for m in said):
            return False
    return True


def instruction_holds(text: str, step: WorkStep, work: Work, index: EvidenceIndex) -> bool:
    known = {i.lexicon_id for i in work.ingredients if i.lexicon_id} | set(_ALWAYS_ALLOWED)
    for i in step.evidence_ids:
        known |= index.names(i)
    mine = [i for i in (work.ingredient(x) for x in step.ingredient_ids) if i is not None]
    return _foods(text, index.lexicon) <= known and _numbers_hold(
        text, step.evidence_ids, mine, work, index
    )


def rewrite(step: WorkStep, work: Work, index: EvidenceIndex) -> bool:
    """Replace the instruction with what was said or shown. False when nothing usable is left. A
    sentence that gives orders to the software is never shown as a cooking step."""
    said = [
        str(index.items[i]["translationEn"] or "").strip()
        for i in index.speech(step.evidence_ids)
        if not any(addresses_software(t) for t in index.spoken_texts(index.utterance_of(i)))
    ]
    shown = [
        str(o["description"]).strip()
        for i in index.visual(step.evidence_ids)
        if index.items[i]["kind"] == "visual_observation"
        for o in index.observations_of(i)
    ]
    for texts in (said, shown):
        good = [
            t
            for t in dict.fromkeys(texts)
            if t and not addresses_software(t) and instruction_holds(t, step, work, index)
        ]
        if good:
            step.instruction_en = " ".join(good)
            work.affected.add(f"{step.id}.instruction")
            work.issues.append(
                Issue(
                    "unsupported_claim",
                    f"{step.id}.instruction",
                    "The wording had an amount, a time or an ingredient that its evidence does "
                    "not have. "
                    "Replaced with what "
                    "was said or shown.",
                    "repaired",
                )
            )
            return True
    return False
