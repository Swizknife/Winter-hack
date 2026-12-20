"""GET /media, POST /retry, POST /cancel (handoff M2.6)."""

from __future__ import annotations

from typing import Any

import pytest

from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.contracts.enums import EvidenceKind, JobStatus, ObservationKind, Provenance
from backend.app.contracts.errors import ErrorCode
from backend.app.contracts.models import (
    Evidence,
    EvidenceBundle,
    Frame,
    JobError,
    RecipeStep,
    Transcript,
    VisualCheckpoint,
    VisualObservation,
)
from backend.app.pipeline.keys import evidence_bundle_key, normalized_key
from backend.tests.api.test_jobs_api import GOOD, Stack, _created, _other_client, stack
from backend.tests.repositories.conftest import BUCKET, make_recipe

__all__ = ["stack"]  # pytest fixture re-used from test_jobs_api
pytestmark = pytest.mark.integration


def _queued(stack: Stack) -> str:
    job_id, key = _created(stack)
    stack.upload(key)
    assert stack.start(job_id).status_code == 202
    return job_id


def _fail(stack: Stack, job_id: str, *, retryable: bool = True) -> None:
    err = JobError(
        code=ErrorCode.PROCESSING_FAILED, stage=None, retryable=retryable, message="Stopped."
    )
    stack.repo.transition(job_id, JobStatus.QUEUED, JobStatus.FAILED, error=err)


# ---------------------------------------------------------------- retry
def test_retry_requeues_with_next_attempt(stack: Stack) -> None:
    job_id = _queued(stack)
    _fail(stack, job_id)
    r = stack.client.post(f"/api/v1/jobs/{job_id}/retry", headers=GOOD)
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "QUEUED" and body["attempts"] == 2 and body["error"] is None
    assert stack.queue.sent == [(job_id, 1), (job_id, 2)]


@pytest.mark.parametrize("case", ["not_failed", "not_retryable", "max_attempts"])
def test_retry_refused(stack: Stack, case: str) -> None:
    job_id = _queued(stack)
    if case != "not_failed":
        _fail(stack, job_id, retryable=case != "not_retryable")
    if case == "max_attempts":
        stack.repo.increment_attempts(job_id)
        stack.repo.increment_attempts(job_id)  # attempts == 3 == MAX_ATTEMPTS
    r = stack.client.post(f"/api/v1/jobs/{job_id}/retry", headers=GOOD)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state_transition"
    assert stack.queue.sent == [(job_id, 1)]


def test_retry_enqueue_failure_restores_failed(stack: Stack) -> None:
    job_id = _queued(stack)
    _fail(stack, job_id)
    stack.queue.fail = True
    r = stack.client.post(f"/api/v1/jobs/{job_id}/retry", headers=GOOD)
    assert r.status_code == 503 and r.json()["error"]["retryable"] is True
    job = stack.repo.get(job_id)
    assert job is not None and job.status is JobStatus.FAILED
    assert job.error is not None and job.error.retryable and job.attempts == 1


# ---------------------------------------------------------------- cancel
@pytest.mark.parametrize("status", ["CREATED", "QUEUED", "EXTRACTING", "NEEDS_REVIEW"])
def test_cancel_from_non_terminal(stack: Stack, status: str) -> None:
    job_id, key = _created(stack)
    path = {
        "CREATED": [],
        "QUEUED": ["UPLOADED", "QUEUED"],
        "EXTRACTING": ["UPLOADED", "QUEUED", "TRANSCRIBING", "EXTRACTING"],
        "NEEDS_REVIEW": [
            "UPLOADED",
            "QUEUED",
            "TRANSCRIBING",
            "EXTRACTING",
            "ANALYZING",
            "VALIDATING",
            "NEEDS_REVIEW",
        ],
    }[status]
    current = JobStatus.CREATED
    for nxt in map(JobStatus, path):
        stack.repo.transition(job_id, current, nxt)
        current = nxt
    r = stack.client.post(f"/api/v1/jobs/{job_id}/cancel", headers=GOOD)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"


@pytest.mark.parametrize("terminal", ["CANCELLED", "FAILED"])
def test_cancel_rejected_from_terminal(stack: Stack, terminal: str) -> None:
    job_id = _queued(stack)
    if terminal == "FAILED":
        _fail(stack, job_id)
    else:
        stack.repo.transition(job_id, JobStatus.QUEUED, JobStatus.CANCELLED)
    r = stack.client.post(f"/api/v1/jobs/{job_id}/cancel", headers=GOOD)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state_transition"


def test_cancel_follows_a_worker_that_moved_on(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker advanced QUEUED -> TRANSCRIBING after our read: cancel still wins."""
    job_id = _queued(stack)
    stale = stack.repo.get(job_id)
    stack.repo.transition(job_id, JobStatus.QUEUED, JobStatus.TRANSCRIBING)
    monkeypatch.setattr(
        "backend.app.auth.owner.DynamoJobRepository.get_for_owner", lambda self, jid, owner: stale
    )
    r = stack.client.post(f"/api/v1/jobs/{job_id}/cancel", headers=GOOD)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"


# ---------------------------------------------------------------- media
def _with_recipe(stack: Stack, job_id: str) -> None:
    frames = [
        Frame(
            id=f"f-{i}",
            t_s=float(i),
            s3_key=f"jobs/{job_id}/frames/f-{i}.jpg",
            width=8,
            height=8,
            sampling="coarse",
            sharpness=None,
        )
        for i in range(1, 5)
    ]
    obs = VisualObservation(
        id="v-1",
        frame_ids=["f-3"],
        start_s=3.0,
        end_s=3.0,
        kind=ObservationKind.INGREDIENT,
        label="ghee",
        lexicon_id=None,
        description="ghee in pan",
        confidence=0.9,
        uncertainty=None,
    )

    def ev(eid: str, kind: EvidenceKind, **kw: Any) -> Evidence:
        base: dict[str, Any] = {
            "utterance_id": None,
            "frame_id": None,
            "observation_id": None,
            "text_original": None,
            "translation_en": None,
            "observation": None,
            "confidence": None,
        }
        return Evidence(
            id=eid,
            kind=kind,
            start_s=1.0,
            end_s=1.0,
            provenance=Provenance.VISUAL,
            **{**base, **kw},
        )

    bundle = EvidenceBundle(
        job_id=job_id,
        transcript=Transcript(job_id=job_id, utterances=[], source="fixture"),
        frames=frames,
        observations=[obs],
        evidence=[
            ev("e-1", EvidenceKind.FRAME, frame_id="f-1"),
            ev("e-2", EvidenceKind.VISUAL_OBSERVATION, observation_id="v-1"),
            ev("e-9", EvidenceKind.FRAME, frame_id="f-4"),  # not referenced by the recipe
        ],
        alignment=[],
    )
    store: S3ObjectStore = stack.app.state.object_store
    store.put_json(evidence_bundle_key(job_id), bundle)
    step = RecipeStep(
        id="s-01",
        order=1,
        instruction_en="Heat ghee",
        instruction_original=None,
        source_utterance_ids=[],
        evidence_ids=["e-2"],
        start_s=1.0,
        end_s=4.0,
        provenance=Provenance.VISUAL,
        visual_checkpoints=[
            VisualCheckpoint(description="glossy", frame_id="f-2", t_s=2.0, evidence_ids=["e-1"])
        ],
        stated_duration=None,
    )
    recipe = make_recipe(job_id, 1).model_copy(update={"steps": [step]})
    stack.repo.put_recipe_version(recipe, None)


def test_media_original_then_normalized_and_referenced_frames(stack: Stack) -> None:
    job_id = _queued(stack)
    r = stack.client.get(f"/api/v1/jobs/{job_id}/media")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    assert "/source/original.mp4" in r.json()["videoUrl"] and r.json()["frameUrls"] == {}

    stack.s3.put_object(Bucket=BUCKET, Key=normalized_key(job_id), Body=b"v")
    _with_recipe(stack, job_id)
    data = stack.client.get(f"/api/v1/jobs/{job_id}/media").json()
    assert "/media/normalized.mp4" in data["videoUrl"]
    assert list(data["frameUrls"]) == ["f-2", "f-1", "f-3"]  # checkpoint, frame ev, obs ev
    assert all("X-Amz-Signature" in u for u in data["frameUrls"].values())
    assert data["expiresAt"].endswith("Z")


def test_media_before_upload_is_404(stack: Stack) -> None:
    job_id, _ = _created(stack)
    r = stack.client.get(f"/api/v1/jobs/{job_id}/media")
    assert r.status_code == 404


def test_lifecycle_routes_hide_other_owners_jobs(stack: Stack) -> None:
    job_id = _queued(stack)
    other = _other_client(stack)
    assert other.get(f"/api/v1/jobs/{job_id}/media").status_code == 404
    for action in ("retry", "cancel"):
        assert other.post(f"/api/v1/jobs/{job_id}/{action}", headers=GOOD).status_code == 404
