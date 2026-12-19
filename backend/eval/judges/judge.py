"""One judge: a text model plus a rubric. The judge never learns which config produced what it is
reading.

Its rationales are kept only with the recordings of the video (backend/eval/recordings.py), which
git ignores, and are never written to a report.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, Field

from backend.app.pipeline.agents.calls import ask
from backend.app.pipeline.agents.ports import ModelRefused, TextModel
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.context import CallBudget, StageError
from backend.app.pipeline.prompts import EVIDENCE_PREAMBLE, evidence_json
from backend.app.pipeline.schemas.base import SchemaModel
from backend.app.pipeline.schemas.verdicts import ClaimVerdicts
from backend.eval.metrics.common import Json, ratio

RUBRICS = Path(__file__).with_name("rubrics")
HOLISTIC = ("faithfulness", "completeness", "beginner_clarity", "voice_preservation")
DISAGREE_BY = 2
ROLE = "judge"
M = TypeVar("M", bound=BaseModel)


class Reasons(SchemaModel):
    """One short reason per score."""

    faithfulness: str
    completeness: str
    beginner_clarity: str
    voice_preservation: str


class JudgeScores(SchemaModel):
    """docs/MODEL_STRATEGY.md §3.5."""

    faithfulness: int = Field(ge=1, le=5)
    completeness: int = Field(ge=1, le=5)
    beginner_clarity: int = Field(ge=1, le=5)
    voice_preservation: int = Field(ge=1, le=5)
    justifications: Reasons
    cited_evidence_ids: list[str]


class SameIngredient(SchemaModel):
    same: bool


def excerpts(bundle: Json) -> list[Json]:
    """The evidence as the judge reads it: what was said and shown. No keys, scores or config."""
    said = {u["id"]: u for u in bundle["transcript"]["utterances"]}
    out = []
    for e in bundle["evidence"]:
        u = said.get(e["utteranceId"], {})
        item = {k: e[k] for k in ("id", "kind", "startS", "endS")}
        if u:
            item |= {"said": u["textOriginal"], "english": u.get("translationEn")}
        elif e["observation"]:
            item["shown"] = e["observation"]
        out.append(item)
    return out


def claims_of(recipe: Json) -> list[tuple[str, str, list[str]]]:
    """(ref, claim, cited evidence) for every ingredient, known amount, step and checkpoint."""
    out: list[tuple[str, str, list[str]]] = []
    for i in recipe["ingredients"]:
        out.append((f"{i['id']}.name", f"{i['name']} is an ingredient.", i["evidenceIds"]))
        q = i["quantity"]
        if q["status"] in ("observed", "estimated"):
            parts = [q["amount"], q["unit"] or q["vagueUnit"], q["descriptorOriginal"]]
            words = " ".join(str(p) for p in parts if p)
            kind = "exactly" if q["status"] == "observed" else "roughly"
            claim = f"The amount of {i['name']} is {kind} {words}."
            out.append((f"{i['id']}.quantity", claim, q["evidenceIds"]))
    for s in recipe["steps"]:
        out.append((f"{s['id']}.instruction", s["instructionEn"], s["evidenceIds"]))
        for n, c in enumerate(s["visualCheckpoints"]):
            out.append((f"{s['id']}.checkpoint[{n}]", c["description"], c["evidenceIds"]))
    return out


class Judge:
    """``budget`` is for one video. ``saved`` gives the place of a video's recorded answers.
    ``unanswered`` counts the questions that got no usable answer: what they were to measure is then
    missing from the report instead of failing the video."""

    def __init__(
        self,
        name: str,
        model: TextModel,
        budget: CallBudget,
        effort: str = "high",
        *,
        saved: Callable[[str], SavedAnswers] | None = None,
    ) -> None:
        self.name, self._model, self._budget, self._effort = name, model, budget, effort
        self._saved, self.unanswered = saved, 0
        self._answers: SavedAnswers | None = None

    def for_video(self, video: str) -> Judge:
        """The same judge with a fresh budget, reading and writing this video's answers."""
        budget = CallBudget(max_llm_calls=self._budget.limits["llm"])
        judge = Judge(self.name, self._model, budget, self._effort, saved=self._saved)
        judge._answers = self._saved(video) if self._saved else None
        return judge

    def _ask(self, rubric: str, data: Any, schema: type[M]) -> M | None:
        system = (RUBRICS / f"{rubric}.md").read_text(encoding="utf-8").strip()
        user = f"{EVIDENCE_PREAMBLE}\n\n<evidence>\n{evidence_json(data)}\n</evidence>"
        try:
            answer = ask(
                self._model,
                self._budget,
                role=ROLE,
                system=system,
                user=user,
                schema=schema,
                effort=self._effort,
                failed="The judge gave no usable answer.",
                answers=self._answers,
            )
        except (ModelRefused, StageError):
            answer = None
        self.unanswered += answer is None
        return answer

    def holistic(self, label: Json, recipe: Json, bundle: Json) -> JudgeScores | None:
        reference = {
            k: label[k] for k in ("dish", "transcript", "ingredients", "steps", "checkpoints")
        }
        shown = {
            k: recipe[k] for k in ("title", "servings", "ingredients", "steps", "clarifications")
        }
        data = {"reference": reference, "recipe": shown, "evidence": excerpts(bundle)}
        return self._ask("holistic", data, JudgeScores)

    def verdicts(self, recipe: Json, bundle: Json) -> dict[str, str]:
        """Claim ref → supported | contradicted | insufficient. Claims without an answer are left
        out."""
        evidence = {e["id"]: e for e in excerpts(bundle)}
        claims = claims_of(recipe)
        data = [
            {"claimRef": r, "claim": t, "evidence": [evidence[i] for i in ids if i in evidence]}
            for r, t, ids in claims
        ]
        answer = self._ask("support", {"claims": data}, ClaimVerdicts) if claims else None
        known = {r for r, _, _ in claims}
        return {
            v.claim_ref: v.verdict
            for v in (answer.verdicts if answer else [])
            if v.claim_ref in known
        }

    def same_ingredient(self, a: str, b: str) -> bool:
        answer = self._ask("same_ingredient", {"a": a, "b": b}, SameIngredient)
        return answer is not None and answer.same


def judge_metrics(scores: dict[str, JudgeScores], verdicts: dict[str, dict[str, str]]) -> Json:
    """Means over the judges that answered, with each judge's own numbers beside them."""
    out: Json = {}
    for field in HOLISTIC:
        each = {name: getattr(s, field) for name, s in scores.items()}
        out[field] = ratio(sum(each.values()), len(each))
        out |= {f"{field}.{name}": float(v) for name, v in each.items()}
    rates: dict[str, list[float]] = {"citation_support_rate": [], "checkpoint_precision": []}
    for found in verdicts.values():
        points = [v for r, v in found.items() if ".checkpoint[" in r]
        for key, values in (
            ("citation_support_rate", list(found.values())),
            ("checkpoint_precision", points),
        ):
            if values:
                rates[key].append(values.count("supported") / len(values))
    for key, r in rates.items():
        out[key] = ratio(sum(r), len(r))
    support = out["citation_support_rate"]
    out["hallucination_rate"] = None if support is None else 1 - support
    return out


def disagreements(
    video: str, scores: dict[str, JudgeScores], verdicts: dict[str, dict[str, str]]
) -> list[dict[str, str]]:
    """Rows for human_review.csv: IDs and scores only, no text from the video."""
    rows = []
    for field in HOLISTIC:
        each = {n: getattr(s, field) for n, s in scores.items()}
        if each and max(each.values()) - min(each.values()) >= DISAGREE_BY:
            rows.append((field, {n: str(v) for n, v in each.items()}))
    for ref in sorted({r for v in verdicts.values() for r in v}):
        each_v = {n: v[ref] for n, v in verdicts.items() if ref in v}
        if len(set(each_v.values())) > 1:
            rows.append((ref, each_v))
    return [
        {
            "video": video,
            "item": item,
            "judges": "; ".join(f"{n}={v}" for n, v in sorted(e.items())),
        }
        for item, e in rows
    ]
