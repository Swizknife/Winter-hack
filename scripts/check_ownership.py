#!/usr/bin/env python3
"""Fail if a branch changes files outside its owner's paths (AGENTS.md §2).

Usage:
    python scripts/check_ownership.py --base origin/develop --branch feature/backend-x
Prints OK and exits 0 when every changed path is allowed for the branch prefix.
"""

from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys

SHARED_ANYONE = ["CHANGELOG.md", "TEAM_INTEGRATION_PLAYBOOK.md"]

CONTRACT_PATHS = [
    "backend/app/contracts/**",
    "contracts/openapi.json",
    "contracts/*.json",
    "docs/INTEGRATION_CONTRACT.md",
]

OWNERS: dict[str, list[str]] = {
    "frontend": [
        "frontend/**",
        "e2e/specs/ui/**",
        "docs/PRD.md",
        "docs/DESIGN.md",
        "handoffs/HANDOFF_MEMBER_1_FRONTEND.md",
        "prompts/AGENT_PROMPT_MEMBER_1_FRONTEND.md",
    ],
    "backend": [
        "backend/app/main.py",
        "backend/m2-work.md",
        "backend/app/api/**",
        "backend/app/services/**",
        "backend/app/repositories/**",
        "backend/app/auth/**",
        "backend/app/export/**",
        "backend/scripts/**",
        "backend/tests/api/**",
        "backend/tests/services/**",
        "backend/tests/repositories/**",
        "backend/tests/contracts/**",
        "docs/DATABASE.md",
        "docs/API.md",
        "handoffs/HANDOFF_MEMBER_2_BACKEND.md",
        "prompts/AGENT_PROMPT_MEMBER_2_BACKEND.md",
    ],
    "ai": [
        "backend/app/pipeline/**",
        "backend/eval/**",
        "backend/tests/pipeline/**",
        "contracts/fixtures/**",
        "scripts/build_vocabulary.py",
        "docs/AI_PIPELINE.md",
        "docs/MODEL_STRATEGY.md",
        "docs/EVALUATION.md",
        "handoffs/HANDOFF_MEMBER_3_AI.md",
        "prompts/AGENT_PROMPT_MEMBER_3_AI.md",
    ],
    "infrastructure": [
        "backend/app/workers/**",
        "backend/app/adapters/**",
        "backend/app/core/**",
        "backend/tests/workers/**",
        "backend/tests/adapters/**",
        "backend/tests/core/**",
        "backend/tests/scripts/**",
        "infra/**",
        "docker-compose*.yml",
        "backend/Dockerfile",
        "Caddyfile",
        ".github/**",
        "scripts/**",
        "e2e/**",
        ".env.example",
        ".gitignore",
        "CODEOWNERS",
        ".gitleaksignore",
        ".dockerignore",
        "pyproject.toml",
        "uv.lock",
        "AGENTS.md",
        "CLAUDE.md",
        "README.md",
        "PLANNING_DELIVERABLE.md",
        "docs/ARCHITECTURE.md",
        "docs/IMPLEMENTATION_PLAN.md",
        "docs/ENVIRONMENT.md",
        "docs/TESTING.md",
        "docs/DEPLOYMENT.md",
        "docs/SECURITY.md",
        "docs/COST_MODEL.md",
        "docs/REPOSITORY_AUDIT.md",
        "docs/submission/**",
        "handoffs/HANDOFF_MEMBER_4_INFRASTRUCTURE.md",
        "handoffs/HANDOFF_TEMPLATE.md",
        "prompts/AGENT_PROMPT_MEMBER_4_INFRASTRUCTURE.md",
    ],
}

# Paths that M4 owns but other members own more specifically.
EXCLUDES: dict[str, list[str]] = {
    "infrastructure": ["scripts/build_vocabulary.py", "e2e/specs/ui/**"],
}


def _match(path: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if pattern.endswith("/**"):
            if path.startswith(pattern[:-2]):
                return True
        elif pattern.count("/") == path.count("/") and fnmatch.fnmatchcase(path, pattern):
            # same depth only: '*' must not cross a '/'
            return True
    return False


def owner_for_branch(branch: str) -> str | None:
    """Return the owner key for a branch name, or 'contract' / None."""
    name = branch.removeprefix("origin/")
    if name.startswith("contract/"):
        return "contract"
    for prefix in ("feature/", "fix/"):
        if name.startswith(prefix):
            rest = name[len(prefix) :]
            for owner in OWNERS:
                if rest == owner or rest.startswith(owner + "-"):
                    return owner
    return None


def violations(owner: str, paths: list[str]) -> list[str]:
    """Return the changed paths the owner is not allowed to modify."""
    if owner == "contract":
        allowed = CONTRACT_PATHS + SHARED_ANYONE
        return [p for p in paths if not _match(p, allowed)]
    bad: list[str] = []
    for path in paths:
        if _match(path, SHARED_ANYONE):
            continue
        if _match(path, CONTRACT_PATHS):
            bad.append(path)
            continue
        if _match(path, EXCLUDES.get(owner, [])) or not _match(path, OWNERS[owner]):
            bad.append(path)
    return bad


def changed_paths(base: str, branch: str) -> list[str]:
    out = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "diff", "--name-only", f"{base}...{branch}"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout
    return [line for line in out.splitlines() if line]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/develop")
    parser.add_argument("--branch", required=True)
    args = parser.parse_args(argv)

    owner = owner_for_branch(args.branch)
    if owner is None:
        print(f"FAIL: branch '{args.branch}' does not use an allowed prefix (AGENTS.md §2)")
        return 1
    bad = violations(owner, changed_paths(args.base, args.branch))
    if bad:
        print(f"FAIL: '{args.branch}' ({owner}) changes paths it does not own:")
        for path in bad:
            print(f"  - {path}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
