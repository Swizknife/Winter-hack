import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "check_ownership.py"
_spec = importlib.util.spec_from_file_location("check_ownership", _PATH)
assert _spec and _spec.loader
co = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(co)


def test_branch_prefixes() -> None:
    assert co.owner_for_branch("feature/frontend-upload") == "frontend"
    assert co.owner_for_branch("origin/feature/backend-sessions") == "backend"
    assert co.owner_for_branch("feature/ai-frames") == "ai"
    assert co.owner_for_branch("fix/infrastructure-ci") == "infrastructure"
    assert co.owner_for_branch("contract/quantity-status") == "contract"
    assert co.owner_for_branch("main") is None
    assert co.owner_for_branch("feature/random") is None


def test_owner_can_change_own_paths() -> None:
    assert co.violations("frontend", ["frontend/src/App.tsx", "CHANGELOG.md"]) == []
    ai_paths = ["backend/app/pipeline/vision.py", "contracts/fixtures/x.json"]
    assert co.violations("ai", ai_paths) == []
    assert co.violations("infrastructure", ["infra/terraform/s3.tf", "docker-compose.yml"]) == []


def test_foreign_paths_rejected() -> None:
    assert co.violations("frontend", ["backend/app/main.py"]) == ["backend/app/main.py"]
    assert co.violations("infrastructure", ["scripts/build_vocabulary.py"]) == [
        "scripts/build_vocabulary.py"
    ]
    assert co.violations("infrastructure", ["e2e/specs/ui/a.spec.ts"]) == ["e2e/specs/ui/a.spec.ts"]


def test_contract_paths_only_on_contract_branch() -> None:
    assert co.violations("backend", ["backend/app/contracts/models.py"]) == [
        "backend/app/contracts/models.py"
    ]
    assert co.violations("contract", ["backend/app/contracts/models.py"]) == []
    assert co.violations("contract", ["frontend/src/a.ts"]) == ["frontend/src/a.ts"]
    # fixtures stay with M3, not contract branches
    assert co.violations("contract", ["contracts/fixtures/a.json"]) == ["contracts/fixtures/a.json"]


def test_m2_work_log_allowed_for_backend() -> None:
    assert co.violations("backend", ["backend/m2-work.md"]) == []
    assert co.violations("ai", ["backend/m2-work.md"]) == ["backend/m2-work.md"]
