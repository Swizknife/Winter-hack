"""Is a judge allowed to grade? Cohen's kappa against two people (docs/EVALUATION.md §5).

    python -m backend.eval.judges.calibrate sheet
    python -m backend.eval.judges.calibrate table rater_a.csv rater_b.csv

``sheet`` draws 30 items from the recorded baseline runs of the **dev** videos. Two members each
fill in the ``score`` column of their own copy, without talking about it. ``table`` compares them
with each other and with the judges, whose answers to the same items are already recorded.

The sheet quotes the videos, so it is written to the recordings folder, which git ignores. The table
holds numbers only and belongs in the reports.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections.abc import Hashable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from backend.eval.dataset import ROOT, EvalError, load_config, load_labels
from backend.eval.judges.judge import HOLISTIC, claims_of, excerpts
from backend.eval.metrics.common import Json
from backend.eval.recordings import replay
from backend.eval.runners import CACHE, CachedRunner
from backend.eval.stats import cohen_kappa, judge_is_trusted, weighted_kappa

ITEMS, MIN_ITEMS = 30, 10
VERDICTS = ("supported", "contradicted", "insufficient")
COLUMNS = ("video", "item", "question", "read", "score")
SCORES = "scores (1-5)"
CLAIMS = "claims"


def _recorded(root: Path) -> list[tuple[Json, Json, Json]]:
    """(label, recipe, bundle) of every dev video."""
    runner, config = CachedRunner(root / CACHE), load_config("baseline", root)
    out = []
    for label in load_labels("dev", root):
        results = runner.run(label["videoId"], config)
        out.append((label, results.recipe, results.bundle))
    return out


def _cell(text: str) -> str:
    """A spreadsheet must not run a cell as a formula."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


def _recipe_text(recipe: Json) -> str:
    claims = [f"{ref}: {text}" for ref, text, _ in claims_of(recipe)]
    asked = [f"asks: {c['question']}" for c in recipe["clarifications"]]
    return "\n".join([recipe["title"], *claims, *asked])


def _evidence_text(items: Sequence[Json]) -> str:
    return "\n".join(
        f"{e['startS']:.1f}-{e['endS']:.1f} s: "
        + (f"{e['said']} ({e['english']})" if "said" in e else str(e.get("shown", "a frame")))
        for e in items
    )


def sheet(root: Path = ROOT, seed: int = 0) -> Path:
    """The same 30 items every time, in a mixed order: every score, then claims until it is
    full."""
    scores, claims = [], []
    for label, recipe, bundle in _recorded(root):
        video, shown = label["videoId"], excerpts(bundle)
        whole = f"{_recipe_text(recipe)}\n\nWhat was said and shown:\n{_evidence_text(shown)}"
        for name in HOLISTIC:
            scores.append((video, name, f"{name.replace('_', ' ')}, 1 to 5 (holistic.md)", whole))
        by_id = {e["id"]: e for e in shown}
        for ref, text, ids in claims_of(recipe):
            cited = _evidence_text([by_id[i] for i in ids if i in by_id])
            claims.append((video, ref, f"{text} {' / '.join(VERDICTS)}? (support.md)", cited))
    rng = random.Random(seed)  # noqa: S311 - a repeatable draw, not security
    rng.shuffle(scores)
    rng.shuffle(claims)
    half = scores[: ITEMS // 2]
    drawn = half + claims[: ITEMS - len(half)]
    rng.shuffle(drawn)
    path = root / CACHE / "rating_sheet.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        writer.writerows([*map(_cell, row), ""] for row in drawn)
    return path


def read_ratings(path: Path) -> dict[tuple[str, str], str]:
    """(video, item) → score of one person. An empty or unknown score is an error: a guess would
    count as an opinion."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for row in rows:
        key, score = (row["video"], row["item"]), (row["score"] or "").strip().lower()
        if score not in (("1", "2", "3", "4", "5") if key[1] in HOLISTIC else VERDICTS):
            raise EvalError(f"{path.name}: {key[0]} {key[1]} has no usable score")
        out[key] = score
    return out


def judge_ratings(root: Path = ROOT) -> dict[str, dict[tuple[str, str], str]]:
    """Judge → the same shape as ``read_ratings``, from the recordings."""
    _, judges, _ = replay(root / CACHE)
    out: dict[str, dict[tuple[str, str], str]] = {j.name: {} for j in judges}
    for label, recipe, bundle in _recorded(root):
        video = label["videoId"]
        for judge in (j.for_video(video) for j in judges):
            found = {(video, ref): v for ref, v in judge.verdicts(recipe, bundle).items()}
            if (given := judge.holistic(label, recipe, bundle)) is not None:
                found |= {(video, name): str(getattr(given, name)) for name in HOLISTIC}
            out[judge.name] |= found
    return out


def _kappa(metric: str, a: Sequence[str], b: Sequence[str]) -> float:
    if metric == CLAIMS:
        categories: tuple[list[Hashable], list[Hashable]] = (list(a), list(b))
        return cohen_kappa(*categories)
    return weighted_kappa([int(x) for x in a], [int(x) for x in b])


def table(
    one: dict[tuple[str, str], str],
    two: dict[tuple[str, str], str],
    judges: dict[str, dict[tuple[str, str], str]],
) -> list[Json]:
    """One row per judge and metric. The judge's agreement with people is the mean of its kappa
    with each of them. ``trusted`` is None when there are too few items to say."""
    if set(one) != set(two):
        raise EvalError("The two people did not rate the same items.")
    groups = {CLAIMS: [k for k in one if k[1] not in HOLISTIC], SCORES: []}
    for name in HOLISTIC:
        groups[name] = [k for k in one if k[1] == name]
        groups[SCORES] += groups[name]
    rows = []
    for judge, given in judges.items():
        for metric, items in groups.items():
            shared = [k for k in items if k in given]
            if not shared:
                continue
            a, b, j = ([r[k] for k in shared] for r in (one, two, given))
            people = _kappa(metric, a, b)
            agrees = (_kappa(metric, j, a) + _kappa(metric, j, b)) / 2
            enough = len(shared) >= MIN_ITEMS
            rows.append(
                {
                    "judge": judge,
                    "metric": metric,
                    "items": len(shared),
                    "humanHuman": round(people, 3),
                    "judgeHuman": round(agrees, 3),
                    "trusted": judge_is_trusted(agrees, people) if enough else None,
                }
            )
    return rows


def markdown(rows: Sequence[Json]) -> str:
    said = {True: "yes", False: "NO, human-only", None: "too few items"}
    lines = [
        "# Judge calibration",
        "",
        "| Judge | Metric | Items | Human-human | Judge-human | Trusted |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['judge']} | {r['metric']} | {r['items']} | {r['humanHuman']:.2f} | "
        f"{r['judgeHuman']:.2f} | {said[r['trusted']]} |"
        for r in rows
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None, *, root: Path = ROOT, out: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="calibrate", description="Judges against two people.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sheet", help="write the items that two people rate")
    compare = commands.add_parser("table", help="compare the two ratings with the judges")
    compare.add_argument("ratings", type=Path, nargs=2)
    args = parser.parse_args(argv)
    try:
        if args.command == "sheet":
            print(sheet(root))
            return 0
        one, two = (read_ratings(p) for p in args.ratings)
        rows = table(one, two, judge_ratings(root))
    except (EvalError, OSError, KeyError) as exc:
        print(f"Cannot calibrate: {exc}", file=sys.stderr)
        return 2
    folder = out or root / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now(UTC):%Y-%m-%d}_judge_calibration"
    (folder / f"{stem}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    (folder / f"{stem}.md").write_text(markdown(rows), encoding="utf-8")
    print(markdown(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
