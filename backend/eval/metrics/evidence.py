"""Citation validity (a guardrail): every cited ID exists and every time lies inside the video."""

from __future__ import annotations

from backend.eval.metrics.common import Json


def citation_metrics(recipe: Json, bundle: Json, duration_s: float) -> Json:
    evidence = {e["id"]: e for e in bundle["evidence"]}
    frames = {f["id"] for f in bundle["frames"]}
    total = good = 0
    bad: list[str] = []

    def cite(owner: str, ids: list[str], required: bool = True) -> None:
        nonlocal total, good
        if required and not ids:
            total += 1
            bad.append(owner)
        for i in ids:
            e = evidence.get(i)
            total += 1
            if e and 0 <= e["startS"] <= e["endS"] <= duration_s + 1.0:
                good += 1
            else:
                bad.append(owner)

    for i in recipe["ingredients"]:
        cite(i["id"], i["evidenceIds"])
        cite(
            f"{i['id']}.quantity",
            i["quantity"]["evidenceIds"],
            i["quantity"]["status"] == "observed",
        )
    for s in recipe["steps"]:
        cite(s["id"], s["evidenceIds"])
        for n, c in enumerate(s["visualCheckpoints"]):
            cite(f"{s['id']}.checkpoint[{n}]", c["evidenceIds"])
            total += 1
            good += c["frameId"] in frames
            if c["frameId"] not in frames:
                bad.append(f"{s['id']}.checkpoint[{n}]")
    for c in recipe["clarifications"]:
        cite(c["id"], c["evidenceIds"])
    return {
        "citation_validity": good / total if total else 1.0,
        "invalid_citations": sorted(set(bad)),
    }
