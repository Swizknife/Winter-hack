#!/usr/bin/env python3
"""Static security guards run in CI (SECURITY.md §2 rows 4, 5, 7, 15, 16, 17, 23).

Usage:
    python scripts/security_guards.py [--root .]
Prints one PASS/FAIL line per guard and exits 1 if any guard fails. Stdlib only.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

CODE_DIRS = ("backend/app", "scripts")
DYNAMO_ALLOWED = "backend/app/repositories/"
# Row 23: no AWS resource literals in application code.
LITERAL_PATTERNS = [
    re.compile(r"arn:aws:[a-z0-9-]+:[a-z0-9-]*:\d{12}:"),
    re.compile(r"\bandaaz-(dev|staging|prod)-\d{12}\b"),
    re.compile(r"https://sqs\.[a-z0-9-]+\.amazonaws\.com/\d{12}/"),
]

Problems = list[str]


def _py_files(root: Path, dirs: tuple[str, ...]) -> Iterator[tuple[str, Path]]:
    for d in dirs:
        base = root / d
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.py")):
            yield p.relative_to(root).as_posix(), p


def _calls(tree: ast.AST) -> Iterator[ast.Call]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


def _parse(path: Path) -> ast.AST | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return None


def no_shell_true(root: Path) -> Problems:
    """Row 7: subprocess is never called with shell=True; os.system is never used."""
    bad: Problems = []
    for rel, p in _py_files(root, CODE_DIRS):
        tree = _parse(p)
        if tree is None:
            continue
        for call in _calls(tree):
            for kw in call.keywords:
                if (
                    kw.arg == "shell"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value is True
                ):
                    bad.append(f"{rel}:{call.lineno} shell=True")
            f = call.func
            if (
                isinstance(f, ast.Attribute)
                and f.attr == "system"
                and isinstance(f.value, ast.Name)
                and f.value.id == "os"
            ):
                bad.append(f"{rel}:{call.lineno} os.system")
    return bad


def dynamodb_only_in_repositories(root: Path) -> Problems:
    """Row 17: only backend/app/repositories/ creates DynamoDB clients or resources."""
    bad: Problems = []
    for rel, p in _py_files(root, ("backend/app",)):
        if rel.startswith(DYNAMO_ALLOWED):
            continue
        tree = _parse(p)
        if tree is None:
            continue
        for call in _calls(tree):
            f = call.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name not in {"client", "resource"} or not call.args:
                continue
            a = call.args[0]
            if isinstance(a, ast.Constant) and a.value in {"dynamodb", "dynamodbstreams"}:
                bad.append(f"{rel}:{call.lineno} {name}({a.value!r})")
    return bad


def no_resource_literals(root: Path) -> Problems:
    """Row 23: no bucket names, account ARNs or queue URLs hardcoded in backend/app."""
    bad: Problems = []
    for rel, p in _py_files(root, ("backend/app",)):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if any(rx.search(line) for rx in LITERAL_PATTERNS):
                bad.append(f"{rel}:{n} AWS resource literal")
    return bad


def _tf(root: Path, name: str) -> str:
    p = root / "infra/terraform" / name
    return p.read_text(encoding="utf-8") if p.exists() else ""


def s3_locked_down(root: Path) -> Problems:
    """Row 4: all four Block Public Access flags, SSE, TLS-only policy, owner-enforced ACLs."""
    tf = _tf(root, "s3.tf")
    if not tf:
        return ["infra/terraform/s3.tf missing"]
    need = {
        "block_public_acls": r"block_public_acls\s*=\s*true",
        "block_public_policy": r"block_public_policy\s*=\s*true",
        "ignore_public_acls": r"ignore_public_acls\s*=\s*true",
        "restrict_public_buckets": r"restrict_public_buckets\s*=\s*true",
        "SSE": r"sse_algorithm\s*=\s*\"(AES256|aws:kms)\"",
        "TLS-only deny": r"aws:SecureTransport",
        "BucketOwnerEnforced": r"BucketOwnerEnforced",
    }
    bad = [f"s3.tf: missing {k}" for k, rx in need.items() if not re.search(rx, tf)]
    if re.search(r"\bacl\s*=\s*\"public", tf):
        bad.append("s3.tf: public ACL")
    return bad


def s3_cors_narrow(root: Path) -> Problems:
    """Row 5: S3 CORS allows only APP_ORIGIN and read/upload methods."""
    tf = _tf(root, "s3.tf")
    m = re.search(r"cors_rule\s*\{(.*?)\n\s*\}", tf, re.S)
    if not m:
        return ["s3.tf: no cors_rule"]
    body = m.group(1)
    bad: Problems = []
    origins = re.search(r"allowed_origins\s*=\s*\[(.*?)\]", body, re.S)
    if not origins or origins.group(1).strip() != "var.app_origin":
        bad.append("s3.tf: allowed_origins must be exactly [var.app_origin]")
    methods = re.search(r"allowed_methods\s*=\s*\[(.*?)\]", body, re.S)
    allowed = {"PUT", "GET", "HEAD"}
    got = set(re.findall(r"\"([A-Z]+)\"", methods.group(1))) if methods else set()
    if not got or not got <= allowed:
        bad.append(f"s3.tf: allowed_methods {sorted(got)} not within {sorted(allowed)}")
    if '"*"' in body:
        bad.append("s3.tf: wildcard in cors_rule")
    return bad


def retries_and_timeouts_bounded(root: Path) -> Problems:
    """Rows 15, 16: botocore timeouts and max 3 attempts; SQS maxReceiveCount 3."""
    bad: Problems = []
    clients = root / "backend/app/adapters/aws/clients.py"
    text = clients.read_text(encoding="utf-8") if clients.exists() else ""
    for rx, label in [
        (r"connect_timeout\s*=\s*5\b", "connect_timeout=5"),
        (r"read_timeout\s*=", "read_timeout"),
        (r"\"max_attempts\"\s*:\s*3\b", "max_attempts 3"),
    ]:
        if not re.search(rx, text):
            bad.append(f"clients.py: missing {label}")
    if not re.search(r"maxReceiveCount\s*=\s*3\b", _tf(root, "sqs.tf")):
        bad.append("sqs.tf: maxReceiveCount must be 3")
    return bad


GUARDS: list[tuple[str, Callable[[Path], Problems]]] = [
    ("#4  S3 public access blocked", s3_locked_down),
    ("#5  S3 CORS narrow", s3_cors_narrow),
    ("#7  no shell=True / os.system", no_shell_true),
    ("#15/16 timeouts and retries bounded", retries_and_timeouts_bounded),
    ("#17 DynamoDB only in repositories/", dynamodb_only_in_repositories),
    ("#23 no hardcoded AWS resources", no_resource_literals),
]


def run(root: Path) -> int:
    failed = 0
    for label, guard in GUARDS:
        problems = guard(root)
        print(f"{'FAIL' if problems else 'PASS'}  {label}")
        for prob in problems:
            print(f"      {prob}")
        failed += bool(problems)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", type=Path)
    args = ap.parse_args(argv)
    return run(args.root.resolve())


if __name__ == "__main__":
    sys.exit(main())
