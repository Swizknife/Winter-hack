"""DynamoJobRepository against moto (DATABASE.md A1-A13, A16)."""

from __future__ import annotations

from typing import Any

import pytest

from backend.app.contracts.enums import JobStatus as S
from backend.app.contracts.enums import StageName, StageState
from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.contracts.models import JobError, StageInfo
from backend.app.contracts.state_machine import InvalidStateTransition
from backend.app.repositories import keys
from backend.app.repositories.jobs import INLINE_BODY_LIMIT, DynamoJobRepository

from .conftest import BUCKET, OTHER, OWNER, TABLE, make_job, make_recipe

pytestmark = pytest.mark.integration


def _queued(repo: DynamoJobRepository, n: int = 1) -> str:
    job = make_job(n)
    repo.create(job, OWNER)
    repo.transition(job.id, S.CREATED, S.UPLOADED)
    repo.transition(job.id, S.UPLOADED, S.QUEUED)
    return job.id


def _raw(ddb: Any, job_id: str, sk: str = "META") -> dict[str, Any]:
    key = {"PK": {"S": keys.job_pk(job_id)}, "SK": {"S": sk}}
    item: dict[str, Any] = ddb.get_item(TableName=TABLE, Key=key)["Item"]
    return item


# ---------------------------------------------------------------- A1-A3
def test_create_and_get_round_trip(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    assert repo.get(job.id) == job
    assert repo.get("job_" + "9" * 26) is None


def test_internal_attributes_stored_but_never_returned(repo: DynamoJobRepository, aws) -> None:  # type: ignore[no-untyped-def]
    job = make_job()
    repo.create(job, OWNER)
    item = _raw(aws[0], job.id)
    assert item["ownerHash"]["S"] == OWNER
    assert item["GSI1PK"]["S"] == f"OWNER#{OWNER}"
    assert int(item["ttl"]["N"]) > 0
    assert "ownerHash" not in repo.get(job.id).model_dump(by_alias=True)  # type: ignore[union-attr]


def test_create_twice_fails(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    with pytest.raises(ApiError) as e:
        repo.create(job, OWNER)
    assert e.value.code is ErrorCode.INTERNAL_ERROR


def test_get_for_owner_hides_other_owners_jobs(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    assert repo.get_for_owner(job.id, OWNER) == job
    assert repo.get_for_owner(job.id, OTHER) is None
    assert repo.get_for_owner("job_" + "9" * 26, OWNER) is None


# ---------------------------------------------------------------- A4 / A16
def test_list_paginates_newest_first(repo: DynamoJobRepository) -> None:
    for n in range(5):
        repo.create(make_job(n, created_at=f"2026-12-19T10:0{n}:00.000Z"), OWNER)
    repo.create(make_job(9), OTHER)
    seen: list[str] = []
    cursor = None
    while True:
        page = repo.list_for_owner(OWNER, 2, cursor)
        seen += [j.id for j in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert seen == [make_job(n).id for n in (4, 3, 2, 1, 0)]


def test_list_rejects_tampered_or_foreign_cursor(repo: DynamoJobRepository) -> None:
    for n in range(3):
        repo.create(make_job(n, created_at=f"2026-12-19T10:0{n}:00.000Z"), OWNER)
    cursor = repo.list_for_owner(OWNER, 1, None).next_cursor
    assert cursor
    for bad in ("not-base64!!", "e30", cursor[:-3]):
        with pytest.raises(ApiError) as e:
            repo.list_for_owner(OWNER, 1, bad)
        assert e.value.code is ErrorCode.INVALID_REQUEST
    with pytest.raises(ApiError):
        repo.list_for_owner(OTHER, 1, cursor)  # another owner's cursor


def test_count_active(repo: DynamoJobRepository) -> None:
    repo.create(make_job(1), OWNER)  # CREATED: not active
    _queued(repo, 2)
    _queued(repo, 3)
    cancelled = _queued(repo, 4)
    repo.transition(cancelled, S.QUEUED, S.CANCELLED)
    assert repo.count_active_for_owner(OWNER) == 2
    assert repo.count_active_for_owner(OTHER) == 0


# ---------------------------------------------------------------- A5
def test_transition_conditional_on_expected_status(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    moved = repo.transition(job.id, S.CREATED, S.UPLOADED)
    assert moved.status is S.UPLOADED and moved.updated_at != job.updated_at
    with pytest.raises(InvalidStateTransition) as e:
        repo.transition(job.id, S.CREATED, S.UPLOADED)  # stale expectation
    assert e.value.current is S.UPLOADED


def test_transition_rejects_disallowed_pair_without_writing(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    with pytest.raises(InvalidStateTransition):
        repo.transition(job.id, S.CREATED, S.READY)
    assert repo.get(job.id).status is S.CREATED  # type: ignore[union-attr]


def test_transition_missing_job_is_not_found(repo: DynamoJobRepository) -> None:
    with pytest.raises(ApiError) as e:
        repo.transition("job_" + "9" * 26, S.CREATED, S.UPLOADED)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_transition_sets_and_clears_error(repo: DynamoJobRepository) -> None:
    job_id = _queued(repo)
    err = JobError(code=ErrorCode.PROCESSING_FAILED, stage=None, retryable=True, message="x")
    assert repo.transition(job_id, S.QUEUED, S.FAILED, error=err).error == err
    assert repo.transition(job_id, S.FAILED, S.QUEUED).error is None


# ---------------------------------------------------------------- A6 / A7
def test_claim_moves_queued_to_transcribing(repo: DynamoJobRepository, aws) -> None:  # type: ignore[no-untyped-def]
    job_id = _queued(repo)
    claimed = repo.claim(job_id, "w1", 300)
    assert claimed is not None and claimed.status is S.TRANSCRIBING
    assert _raw(aws[0], job_id)["leaseOwner"]["S"] == "w1"


def test_live_lease_blocks_everyone(repo: DynamoJobRepository) -> None:
    job_id = _queued(repo)
    assert repo.claim(job_id, "w1", 300) is not None
    assert repo.claim(job_id, "w2", 300) is None
    assert repo.claim(job_id, "w1", 300) is None  # not even the holder


def test_expired_lease_is_reclaimed_without_status_change(repo: DynamoJobRepository) -> None:
    job_id = _queued(repo)
    repo.claim(job_id, "w1", -10)  # already expired
    repo.transition(job_id, S.TRANSCRIBING, S.EXTRACTING)
    again = repo.claim(job_id, "w2", 300)
    assert again is not None and again.status is S.EXTRACTING
    assert repo.renew_lease(job_id, "w1", 300) is False
    assert repo.renew_lease(job_id, "w2", 300) is True


def test_claim_refuses_non_worker_states(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    assert repo.claim(job.id, "w1", 300) is None  # CREATED
    job_id = _queued(repo, 2)
    repo.transition(job_id, S.QUEUED, S.CANCELLED)
    assert repo.claim(job_id, "w1", 300) is None
    assert repo.claim("job_" + "9" * 26, "w1", 300) is None


def test_leaving_worker_states_drops_lease(repo: DynamoJobRepository, aws) -> None:  # type: ignore[no-untyped-def]
    job_id = _queued(repo)
    repo.claim(job_id, "w1", 300)
    err = JobError(code=ErrorCode.PROCESSING_FAILED, stage=None, retryable=True, message="x")
    repo.transition(job_id, S.TRANSCRIBING, S.FAILED, error=err)
    assert "leaseOwner" not in _raw(aws[0], job_id)
    repo.transition(job_id, S.FAILED, S.QUEUED)  # retry
    assert repo.claim(job_id, "w2", 300) is not None  # immediately claimable


# ---------------------------------------------------------------- A8 / A9
def test_set_stage_and_increment_attempts(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    info = StageInfo(state=StageState.DONE, started_at="a", finished_at="b", detail="12 frames")
    repo.set_stage(job.id, StageName.VISION, info)
    got = repo.get(job.id)
    assert got is not None and got.stage_progress[StageName.VISION] == info
    assert got.stage_progress[StageName.NORMALIZE].state is StageState.PENDING
    assert repo.increment_attempts(job.id) == 1
    assert repo.increment_attempts(job.id) == 2
    missing = "job_" + "9" * 26
    with pytest.raises(ApiError):
        repo.set_stage(missing, StageName.VISION, info)
    with pytest.raises(ApiError):
        repo.increment_attempts(missing)


# ---------------------------------------------------------------- A10-A12
def test_recipe_versions(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    assert repo.get_recipe(job.id) is None
    v1, v2 = make_recipe(job.id, 1), make_recipe(job.id, 2)
    repo.put_recipe_version(v1, None)
    repo.put_recipe_version(v2, 1)
    assert repo.get(job.id).current_recipe_version == 2  # type: ignore[union-attr]
    assert repo.get_recipe(job.id) == v2
    assert repo.get_recipe(job.id, 1) == v1
    assert repo.get_recipe(job.id, 7) is None
    assert repo.get_recipe(job.id, 0) is None
    versions = repo.list_recipe_versions(job.id)
    assert [(v.version, v.parent_version, v.created_by.value) for v in versions] == [
        (1, None, "pipeline"),
        (2, 1, "user"),
    ]


def test_stale_version_conflicts(repo: DynamoJobRepository) -> None:
    job = make_job()
    repo.create(job, OWNER)
    repo.put_recipe_version(make_recipe(job.id, 1), None)
    with pytest.raises(ApiError) as e:
        repo.put_recipe_version(make_recipe(job.id, 1), None)  # v1 already written
    assert e.value.code is ErrorCode.VERSION_CONFLICT
    assert e.value.details == {"currentVersion": 1}
    with pytest.raises(ValueError):
        repo.put_recipe_version(make_recipe(job.id, 3), 1)  # version must be expected + 1


def test_second_writer_from_same_base_loses(repo: DynamoJobRepository) -> None:
    """Two editors both start from v1; the second write of v2 must be a 409.
    (moto is not atomic across threads, so true concurrency is checked on real AWS at G3.)"""
    job = make_job()
    repo.create(job, OWNER)
    repo.put_recipe_version(make_recipe(job.id, 1), None)
    repo.put_recipe_version(make_recipe(job.id, 2, "editor A"), 1)
    with pytest.raises(ApiError) as e:
        repo.put_recipe_version(make_recipe(job.id, 2, "editor B"), 1)
    assert e.value.code is ErrorCode.VERSION_CONFLICT
    assert e.value.details == {"currentVersion": 2}
    assert repo.get_recipe(job.id).description == "editor A"  # type: ignore[union-attr]


def test_large_recipe_body_goes_to_s3(repo: DynamoJobRepository, aws) -> None:  # type: ignore[no-untyped-def]
    ddb, s3 = aws
    job = make_job()
    repo.create(job, OWNER)
    big = make_recipe(job.id, 1, description="x" * (INLINE_BODY_LIMIT + 1))
    repo.put_recipe_version(big, None)
    item = _raw(ddb, job.id, keys.recipe_sk(1))
    assert "body" not in item
    assert item["bodyS3Key"]["S"] == f"jobs/{job.id}/artifacts/recipe_v1.json"
    s3.head_object(Bucket=BUCKET, Key=item["bodyS3Key"]["S"])
    assert repo.get_recipe(job.id) == big


def test_recipe_for_missing_job(repo: DynamoJobRepository) -> None:
    with pytest.raises(ApiError) as e:
        repo.put_recipe_version(make_recipe("job_" + "9" * 26, 1), None)
    assert e.value.code is ErrorCode.NOT_FOUND


# ---------------------------------------------------------------- A13
def test_delete_removes_every_item_and_is_idempotent(repo: DynamoJobRepository, aws) -> None:  # type: ignore[no-untyped-def]
    ddb = aws[0]
    job, keep = make_job(1), make_job(2)
    repo.create(job, OWNER)
    repo.create(keep, OWNER)
    for v in range(1, 31):  # > one BatchWriteItem of 25
        repo.put_recipe_version(make_recipe(job.id, v), v - 1 if v > 1 else None)
    repo.delete_job(job.id)
    left = ddb.query(
        TableName=TABLE,
        KeyConditionExpression="PK = :pk",
        ExpressionAttributeValues={":pk": {"S": keys.job_pk(job.id)}},
    )
    assert left["Count"] == 0
    assert repo.get(keep.id) == keep
    repo.delete_job(job.id)  # second run is safe


def test_make_job_repository_reads_settings(settings, aws) -> None:  # type: ignore[no-untyped-def]
    from backend.app.repositories.jobs import make_job_repository

    repo = make_job_repository(settings)
    job = make_job()
    repo.create(job, OWNER)
    assert repo.get(job.id) == job


def test_satisfies_contract_protocol(repo: DynamoJobRepository) -> None:
    from backend.app.contracts.ports import JobRepository

    typed: JobRepository = repo  # mypy checks the structural match
    assert typed is repo
