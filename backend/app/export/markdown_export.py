"""Markdown export (API.md §2.12): status label on every quantity, a time link on every step,
the cook's original words kept, and a note on where the recipe came from."""

from __future__ import annotations

from backend.app.contracts.enums import ClarificationStatus, QtyStatus
from backend.app.contracts.models import Ingredient, Quantity, Recipe

STATUS_LABEL = {
    QtyStatus.OBSERVED: "(observed)",
    QtyStatus.ESTIMATED: "(estimated)",
    QtyStatus.CONFIRMED: "(confirmed by you)",
    QtyStatus.UNKNOWN: "(unknown)",
}


def timestamp(seconds: float) -> str:
    whole = int(seconds)
    return f"[{whole // 60:02d}:{whole % 60:02d}]"


def _amount(q: Quantity) -> str:
    if q.status is QtyStatus.UNKNOWN:
        return "amount not known"
    parts: list[str] = []
    if q.amount is not None:
        parts.append(f"{q.amount:g}")
    if q.unit is not None:
        parts.append(q.unit.value)
    elif q.vague_unit:
        parts.append(q.vague_unit)
    text = " ".join(parts) or "some"
    if q.descriptor_original:
        text += f" — “{q.descriptor_original}”"
    return text


def _ingredient(ing: Ingredient) -> str:
    name = ing.name + (f" ({ing.name_original})" if ing.name_original else "")
    line = f"- **{name}**: {_amount(ing.quantity)} {STATUS_LABEL[ing.quantity.status]}"
    if ing.notes:
        line += f"  \n  _{ing.notes}_"
    return line


def export_markdown(recipe: Recipe) -> bytes:
    out: list[str] = [f"# {recipe.title}"]
    if recipe.title_original:
        out.append(f"_{recipe.title_original}_")
    if recipe.description:
        out += ["", recipe.description]
    if recipe.servings:
        out += ["", f"**Serves:** {recipe.servings}"]

    out += ["", "## Ingredients", ""]
    out += [_ingredient(i) for i in recipe.ingredients] or ["_None listed._"]

    out += ["", "## Steps", ""]
    for step in sorted(recipe.steps, key=lambda s: s.order):
        line = f"{step.order}. {timestamp(step.start_s)} {step.instruction_en}"
        if step.stated_duration:
            line += f" ({step.stated_duration})"
        out.append(line)
        if step.instruction_original:
            out.append(f"   > {step.instruction_original}")
        for cp in step.visual_checkpoints:
            out.append(f"   - Look for {timestamp(cp.t_s)}: {cp.description}")

    open_questions = [c for c in recipe.clarifications if c.status is ClarificationStatus.OPEN]
    if open_questions:
        out += ["", "## Still to confirm", ""]
        out += [f"- {timestamp(c.at_s)} {c.question}" for c in open_questions]

    out += [
        "",
        "---",
        "",
        f"_Recipe version {recipe.version}, made by ANDAAZ SE from a family cooking video. "
        "Amounts marked (estimated) are the cook's own approximations and were never turned into "
        "exact measurements; (observed) means the cook said the amount or it was on a label; "
        "(confirmed by you) means you confirmed it. Times like [00:35] point into the video._",
        "",
    ]
    return "\n".join(out).encode()
