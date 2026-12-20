"""GET /recipe, GET /recipe/versions, PATCH /answers with M3's golden fixtures (handoff M2.7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.app.auth.owner import COOKIE_NAME, hash_token
from backend.app.contracts.models import EvidenceBundle, Job, Recipe
from backend.app.pipeline.keys import evidence_bundle_key
from backend.tests.api.test_jobs_api import GOOD, Stack, _other_client, stack

__all__ = ["stack"]
pytestmark = pytest.mark.integration

FIX = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
JOB_ID = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"


def _load(name: str) -> Any:
    return json.loads((FIX / name).read_text())


def _seed(stack: Stack, *, with_recipe: bool = True) -> str:
    job = Job.model_validate({**_load("job_needs_review.json"), "currentRecipeVersion": None})
    stack.repo.create(job, hash_token(stack.client.cookies[COOKIE_NAME]))
    stack.app.state.object_store.put_json(
        evidence_bundle_key(JOB_ID), EvidenceBundle.model_validate(_load("evidence_bundle.json"))
    )
    if with_recipe:
        stack.repo.put_recipe_version(Recipe.model_validate(_load("recipe_v1.json")), None)
    return JOB_ID


def _patch(stack: Stack, body: dict[str, Any]) -> Any:
    return stack.client.patch(f"/api/v1/jobs/{JOB_ID}/answers", json=body, headers=GOOD)


def test_recipe_not_ready(stack: Stack) -> None:
    _seed(stack, with_recipe=False)
    for path in ("recipe", "recipe/versions"):
        r = stack.client.get(f"/api/v1/jobs/{JOB_ID}/{path}")
        assert r.status_code == 409 and r.json()["error"]["message"] == "Recipe not ready."


def test_get_recipe_with_only_referenced_evidence(stack: Stack) -> None:
    _seed(stack)
    data = stack.client.get(f"/api/v1/jobs/{JOB_ID}/recipe").json()
    assert data["recipe"]["version"] == 1
    ids = {e["id"] for e in data["evidence"]}
    bundle_ids = {e["id"] for e in _load("evidence_bundle.json")["evidence"]}
    assert ids and ids < bundle_ids  # a strict subset: only what the recipe cites
    assert "url" not in json.dumps(data["evidence"]).lower()
    assert stack.client.get(f"/api/v1/jobs/{JOB_ID}/recipe?version=7").status_code == 404
    assert stack.client.get(f"/api/v1/jobs/{JOB_ID}/recipe?version=0").status_code == 400


def test_golden_answer_flow_reaches_ready(stack: Stack) -> None:
    _seed(stack)
    r = _patch(stack, _load("answers_c01_tbsp.json"))
    assert r.status_code == 200
    body = r.json()
    assert body["recipe"]["version"] == 2 and body["recipe"]["parentVersion"] == 1
    ghee = next(i for i in body["recipe"]["ingredients"] if i["id"] == "i-02")
    assert ghee["quantity"]["unit"] == "tbsp" and ghee["quantity"]["status"] == "confirmed"
    assert body["job"]["status"] == "READY" and body["job"]["currentRecipeVersion"] == 2

    versions = stack.client.get(f"/api/v1/jobs/{JOB_ID}/recipe/versions").json()["items"]
    assert [(v["version"], v["createdBy"]) for v in versions] == [(2, "user"), (1, "pipeline")]
    assert versions[0]["changeSummary"] == "Answered c-01: the ghee was 1 tablespoon."
    assert (
        stack.client.get(f"/api/v1/jobs/{JOB_ID}/recipe?version=1").json()["recipe"]["version"] == 1
    )  # old versions stay readable


def test_stale_expected_version_is_409(stack: Stack) -> None:
    _seed(stack)
    edit = {"op": "update_title", "targetId": None, "value": {"title": "A"}}
    assert _patch(stack, {"expectedVersion": 1, "edits": [edit]}).status_code == 200
    r = _patch(stack, {"expectedVersion": 1, "edits": [edit]})  # second editor, same base
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "version_conflict"
    assert r.json()["error"]["details"] == {"currentVersion": 2}


def test_edit_without_answer_keeps_needs_review_until_finalize(stack: Stack) -> None:
    _seed(stack)
    edit = {"op": "update_title", "targetId": None, "value": {"title": "Dadi's halwa"}}
    r = _patch(stack, {"expectedVersion": 1, "edits": [edit]})
    assert r.json()["job"]["status"] == "NEEDS_REVIEW"  # c-01 is still open and blocking
    r = _patch(stack, {"expectedVersion": 2, "finalize": True})
    assert r.status_code == 200 and r.json()["job"]["status"] == "READY"
    assert r.json()["recipe"]["version"] == 2  # finalize alone writes no new version


def test_invalid_patches(stack: Stack) -> None:
    _seed(stack)
    assert _patch(stack, {"expectedVersion": 1}).status_code == 400  # nothing to change
    bad = {"expectedVersion": 1, "answers": [{"clarificationId": "c-77", "choice": "confirm"}]}
    assert _patch(stack, bad).json()["error"]["code"] == "invalid_request"
    observed = {"amount": 1.0, "unit": "cup", "status": "observed"}
    r = _patch(
        stack,
        {
            "expectedVersion": 1,
            "edits": [
                {"op": "update_ingredient", "targetId": "i-03", "value": {"quantity": observed}}
            ],
        },
    )
    assert r.status_code == 400
    assert stack.client.get(f"/api/v1/jobs/{JOB_ID}/recipe").json()["recipe"]["version"] == 1


def test_recipe_routes_hide_other_owners(stack: Stack) -> None:
    _seed(stack)
    other = _other_client(stack)
    assert other.get(f"/api/v1/jobs/{JOB_ID}/recipe").status_code == 404
    assert other.get(f"/api/v1/jobs/{JOB_ID}/recipe/versions").status_code == 404
    r = other.patch(
        f"/api/v1/jobs/{JOB_ID}/answers", json=_load("answers_c01_tbsp.json"), headers=GOOD
    )
    assert r.status_code == 404
