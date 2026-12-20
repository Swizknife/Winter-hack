"""Run the evaluation: ``python -m backend.eval.run_eval --config baseline --split dev --mode
replay``.

``replay`` is free: the synthetic fixture, or the recordings of earlier live runs. ``live`` costs
money and needs AWS (backend/eval/live.py).

Exit codes: 0 fine, 1 a guardrail failed or a headline metric regressed, 2 the run could not start.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.app.pipeline.config import PROMPT_VERSION
from backend.app.pipeline.fakes import FakeEmbedder
from backend.eval.dataset import ROOT, SPLITS, EvalError, load_config, load_labels
from backend.eval.harness import HEADLINE, compare, evaluate, regressions
from backend.eval.judges.judge import Judge
from backend.eval.live import Spend, connect, live_settings
from backend.eval.metrics.common import Embed
from backend.eval.recordings import EvalModels, replay
from backend.eval.runners import CACHE, CachedRunner, FixtureRunner, Runner


def git_sha() -> str:
    git = shutil.which("git")
    if git is None:
        return "nogit"
    done = subprocess.run(  # noqa: S603 - argument list, no shell
        [git, "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "nogit"


def _show(value: Any) -> str:
    return f"{value:.3f}" if isinstance(value, int | float) else "not measured"


def _short(model_id: str) -> str:
    """Without the account number that an inference profile's ARN holds."""
    return model_id.rpartition("/")[2]


def markdown(report: dict[str, Any]) -> str:
    lines = [f"# Evaluation: {report['config']} on {report['split']}", ""]
    if report["split"] == "fixture":
        lines += [
            "**Synthetic sample.** It checks the harness. It says nothing about real accuracy.",
            "",
        ]
    if report["models"]:
        lines += [f"- {role}: `{_short(m)}`" for role, m in report["models"].items()]
        lines += [f"- graded by {n}: `{_short(m)}`" for n, m in report["gradedBy"].items()]
        lines += [""]
    if "spentUsd" in report:
        lines += [f"This run cost about ${report['spentUsd']:.2f}.", ""]
    gate = report["guardrails"]
    lines += [f"Guardrails: **{'passed' if gate['passed'] else 'FAILED'}**", ""]
    lines += [f"- {name}: {'yes' if ok else 'NO'}" for name, ok in gate.items() if name != "passed"]
    lines += ["", "| Metric | Mean | Videos |", "|---|---|---|"]
    for name in HEADLINE:
        a = report["averages"].get(name)
        lines.append(f"| **{name}** | {_show(a and a['mean'])} | {a['videos'] if a else 0} |")
    for name, a in report["averages"].items():
        if name not in HEADLINE:
            lines.append(f"| {name} | {_show(a['mean'])} | {a['videos']} |")
    if report.get("regressions"):
        lines += ["", "## Regressions", "", *(f"- {r}" for r in report["regressions"])]
    if report.get("comparison"):
        lines += ["", f"## Change from {report['comparedWith']}", ""]
        lines += ["| Metric | Change | 95 % interval |", "|---|---|---|"]
        lines += [
            f"| {n} | {c['delta']:+.3f} | {c['low']:+.3f} to {c['high']:+.3f} |"
            for n, c in report["comparison"].items()
        ]
    if report["errors"]:
        lines += ["", "## Failed videos", "", *(f"- {v}: {e}" for v, e in report["errors"].items())]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None, *, root: Path = ROOT, out: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_eval", description="Evaluate the recipe pipeline.")
    parser.add_argument("--config", default="baseline")
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--mode", choices=("replay", "live"), default="replay")
    parser.add_argument(
        "--compare", metavar="CONFIG", help="also run this config and report the change from it"
    )
    parser.add_argument("--no-judges", action="store_true", help="live: measure without judges")
    parser.add_argument(
        "--fresh", action="store_true", help="live: pay again for what is recorded already"
    )
    args = parser.parse_args(argv)
    try:
        config, labels = load_config(args.config, root), load_labels(args.split, root)
        other = load_config(args.compare, root) if args.compare else None
        cache = root / CACHE
        runner: Runner = CachedRunner(cache)
        embed: Embed = FakeEmbedder().embed_texts
        judges: list[Judge] = []
        graders, spend = EvalModels("fake"), Spend(0)
        if args.mode == "live":
            if args.split == "fixture":
                raise EvalError("The fixture is synthetic and has no video. It can only replay.")
            videos = [label["videoId"] for label in labels]
            runner, embed, judges, graders, spend = connect(
                live_settings(),
                root,
                cache,
                videos,
                [config, *([other] if other else [])],
                judges=not args.no_judges,
                fresh=args.fresh,
            )
        elif args.split == "fixture":
            runner = FixtureRunner()
        else:
            embed, judges, graders = replay(cache)
        report, review = evaluate(labels, config, runner, embed, judges)
        report |= {"split": args.split, "mode": args.mode, "promptVersion": PROMPT_VERSION}
        report["gradedBy"] = {"similarity": graders.embedding, **graders.judges}
        if other is not None:
            before, _ = evaluate(labels, other, runner, embed, judges)
            report |= {"comparedWith": other.name, "comparison": compare(before, report)}
        if args.mode == "live":
            report["spentUsd"] = round(spend.usd, 4)
    except EvalError as exc:
        print(f"Cannot run: {exc}", file=sys.stderr)
        return 2
    baseline = root / "baseline.json"
    if args.split != "fixture" and baseline.is_file():
        report["regressions"] = regressions(
            report, json.loads(baseline.read_text(encoding="utf-8"))
        )
    folder = out or root / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now(UTC):%Y-%m-%d}_{git_sha()}_{config.name}_{args.split}"
    text = markdown(report)
    (folder / f"{stem}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (folder / f"{stem}.md").write_text(text, encoding="utf-8")
    if review:
        with (folder / f"{stem}_human_review.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, ["video", "item", "judges"])
            writer.writeheader()
            writer.writerows(review)
    print(text)
    return 0 if report["guardrails"]["passed"] and not report.get("regressions") else 1


if __name__ == "__main__":
    raise SystemExit(main())
