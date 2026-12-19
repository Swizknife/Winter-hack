"""Each security guard passes on the repo and fails on a planted violation."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from scripts import security_guards as sg

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A copy of the parts of the repo the guards read."""
    for rel in ("backend/app", "scripts", "infra/terraform"):
        shutil.copytree(
            REPO / rel,
            tmp_path / rel,
            ignore=shutil.ignore_patterns(".terraform", "__pycache__"),
        )
    return tmp_path


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _sub(root: Path, rel: str, old: str, new: str) -> None:
    p = root / rel
    text = p.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {rel}"
    p.write_text(text.replace(old, new), encoding="utf-8")


def test_repo_passes_every_guard(capsys: pytest.CaptureFixture[str]) -> None:
    assert sg.run(REPO) == 0
    assert "FAIL" not in capsys.readouterr().out


def test_copy_passes(root: Path) -> None:
    assert sg.run(root) == 0


def test_shell_true_caught(root: Path) -> None:
    _write(root, "backend/app/bad.py", "import subprocess\nsubprocess.run('ls', shell=True)\n")
    assert sg.no_shell_true(root) == ["backend/app/bad.py:2 shell=True"]


def test_os_system_caught(root: Path) -> None:
    _write(root, "scripts/bad.py", "import os\nos.system('ls')\n")
    assert sg.no_shell_true(root) == ["scripts/bad.py:2 os.system"]


def test_dynamodb_outside_repositories_caught(root: Path) -> None:
    _write(root, "backend/app/services/x.py", "import boto3\nboto3.resource('dynamodb')\n")
    assert sg.dynamodb_only_in_repositories(root) == [
        "backend/app/services/x.py:2 resource('dynamodb')"
    ]


def test_dynamodb_inside_repositories_allowed(root: Path) -> None:
    _write(root, "backend/app/repositories/jobs.py", "import boto3\nboto3.client('dynamodb')\n")
    assert sg.dynamodb_only_in_repositories(root) == []


@pytest.mark.parametrize(
    "literal",
    [
        "arn:aws:sqs:ap-south-1:" + "1" * 12 + ":andaaz-dev-jobs",
        "andaaz-dev-" + "2" * 12,
        "https://sqs.ap-south-1.amazonaws.com/" + "3" * 12 + "/q",
    ],
)
def test_resource_literal_caught(root: Path, literal: str) -> None:
    _write(root, "backend/app/x.py", f"X = {literal!r}\n")
    assert sg.no_resource_literals(root) == ["backend/app/x.py:1 AWS resource literal"]


@pytest.mark.parametrize(
    "flag",
    ["block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"],
)
def test_public_access_flag_off_caught(root: Path, flag: str) -> None:
    text = (root / "infra/terraform/s3.tf").read_text(encoding="utf-8")
    text = re.sub(rf"{flag}(\s*)=\s*true", rf"{flag}\1= false", text)
    _write(root, "infra/terraform/s3.tf", text)
    assert sg.s3_locked_down(root) == [f"s3.tf: missing {flag}"]


def test_tls_policy_removed_caught(root: Path) -> None:
    _sub(root, "infra/terraform/s3.tf", "aws:SecureTransport", "aws:SourceIp")
    assert "s3.tf: missing TLS-only deny" in sg.s3_locked_down(root)


def test_cors_wildcard_origin_caught(root: Path) -> None:
    _sub(root, "infra/terraform/s3.tf", "[var.app_origin]", '["*"]')
    assert sg.s3_cors_narrow(root)


def test_cors_delete_method_caught(root: Path) -> None:
    _sub(root, "infra/terraform/s3.tf", '["PUT", "GET", "HEAD"]', '["PUT", "GET", "DELETE"]')
    assert sg.s3_cors_narrow(root)


def test_unbounded_retries_caught(root: Path) -> None:
    _sub(root, "backend/app/adapters/aws/clients.py", '"max_attempts": 3', '"max_attempts": 10')
    _sub(root, "infra/terraform/sqs.tf", "maxReceiveCount     = 3", "maxReceiveCount     = 50")
    assert sg.retries_and_timeouts_bounded(root) == [
        "clients.py: missing max_attempts 3",
        "sqs.tf: maxReceiveCount must be 3",
    ]


def test_main_exit_code(root: Path) -> None:
    assert sg.main(["--root", str(root)]) == 0
    _write(root, "scripts/bad.py", "import subprocess\nsubprocess.call('x', shell=True)\n")
    assert sg.main(["--root", str(root)]) == 1
