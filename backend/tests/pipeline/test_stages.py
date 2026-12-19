"""``stages.py`` (INTEGRATION_CONTRACT §8.2) driven by the worker's own Runner.

The repository below follows the contract's state machine and uses the contract's types, as M2's
will. ``workers/deps.py`` still holds stand-ins for those types, and the runner compares enum
members with ``is``, so the ``worker`` fixture loads the runner with the real ones. The runner also
leaves out ``StageInfo`` fields that the contract requires (they may be null, not missing), which
``stage_info`` fills in. Once the worker does both itself, the fixture changes nothing.
"""

# ruff: noqa: E402 - the worker needs boto3 and this file moto; without them it is skipped
from __future__ import annotations

import importlib
import json
import logging
import shutil
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("boto3")
pytest.importorskip("moto")

import boto3
from botocore.exceptions import ClientError
from moto import mock_aws

import backend.app.workers.cleanup
import backend.app.workers.heartbeat
import backend.app.workers.retry
import backend.app.workers.runner  # noqa: F401 - loaded so that the fixture can put it back
from backend.app import workers
from backend.app.adapters.aws.s3 import S3ObjectStore
from backend.app.adapters.queue import QueueMessage
from backend.app.contracts import enums, errors, models, ports, state_machine
from backend.app.contracts.enums import JobStatus, StageName, StageState
from backend.app.contracts.errors import ErrorCode
from backend.app.contracts.models import Job, JobError, Recipe, StageInfo
from backend.app.core.logging import JobLogger
from backend.app.core.settings import Settings
from backend.app.pipeline import context, keys
from backend.app.pipeline.calibration import isotonic
from backend.app.pipeline.context import StageError
from backend.app.pipeline.fakes import (
    FakeEmbedder,
    FakeFFmpeg,
    FakeTextModel,
    FakeTranscriber,
    FakeVideo,
    FakeVision,
    MemoryRecipes,
)
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.schemas.speech import SpeechNormalizationOutput
from backend.app.pipeline.stages import STAGES, Models, PipelineContext, build_context
from backend.app.workers import deps
from backend.tests.pipeline.awskit import (
    PretendAws,
    Store,
    aws_settings,
    fixture,
    fixture_settings,
    recorded_video,
)
from backend.tests.pipeline.bedrockkit import Asked, Bedrock, HttpError, serve

JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2b7"  # not the job the fixtures were recorded for


# --- stand-ins for what M2 and M4 own -------------------------------------------------------------


class Repository(MemoryRecipes):
    """In memory, with the contract's types and transitions."""

    def __init__(self, job: Job) -> None:
        super().__init__()
        self.job = job
        self.moves: list[str] = []
        self.lock = threading.Lock()

    def get(self, job_id: str) -> Job | None:
        return self.job.model_copy(deep=True) if job_id == self.job.id else None

    def claim(self, job_id: str, worker_id: str, lease_s: int) -> Job | None:
        if self.job.status is JobStatus.QUEUED:
            self._set(status=JobStatus.TRANSCRIBING)
        return self.get(job_id)

    def renew_lease(self, job_id: str, worker_id: str, lease_s: int) -> bool:
        return True

    def transition(
        self, job_id: str, expected: JobStatus, new: JobStatus, *, error: JobError | None = None
    ) -> Job:
        if self.job.status is not expected:
            raise state_machine.InvalidStateTransition(self.job.status, new)
        state_machine.check_transition(expected, new)
        self._set(status=new, error=error)
        self.moves.append(new.value)
        return self.job

    def set_stage(self, job_id: str, stage: StageName, info: StageInfo) -> None:
        with self.lock:
            self._set(stage_progress={**self.job.stage_progress, stage: info})

    def _set(self, **changes: Any) -> None:
        self.job = Job.model_validate({**self.job.model_dump(), **changes})


@dataclass
class Queue:
    acked: list[str] = field(default_factory=list)

    def ack(self, msg: Any) -> None:
        self.acked.append(msg.receipt_handle)

    def extend(self, msg: Any, visibility_s: int) -> None: ...


def stage_info(**given: Any) -> StageInfo:
    return StageInfo(**{"started_at": None, "finished_at": None, "detail": None, **given})


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> Any:
    real = {
        **{n: getattr(enums, n) for n in ("JobStatus", "StageName", "StageState")},
        **{n: getattr(models, n) for n in ("Job", "JobError")},
        "StageInfo": stage_info,
        "ErrorCode": errors.ErrorCode,
        "ALLOWED": state_machine.ALLOWED,
        "InvalidStateTransition": state_machine.InvalidStateTransition,
        "StageError": context.StageError,
        "StageResult": ports.StageResult,
    }
    for name, value in real.items():
        monkeypatch.setattr(deps, name, value)
    for name in ("cleanup", "heartbeat", "retry", "runner"):
        monkeypatch.delitem(sys.modules, f"backend.app.workers.{name}")
        monkeypatch.setattr(workers, name, None)
    return importlib.import_module("backend.app.workers.runner")


# --- one job --------------------------------------------------------------------------------------


def new_job(**changes: Any) -> Job:
    return Job.model_validate({**fixture("job_queued.json"), "id": JOB, **changes})


def replays(_job: Job) -> Models:
    return Models(FakeTranscriber(), FakeVision(), FakeTextModel(), FakeEmbedder())


@dataclass
class Run:
    outcome: str
    repository: Repository
    store: Any
    queue: Queue

    @property
    def job(self) -> Job:
        return self.repository.job

    @property
    def recipe(self) -> dict[str, Any]:
        stored = self.repository.get_recipe(JOB)
        assert isinstance(stored, Recipe)
        return wire(stored)


def drive(
    worker: Any,
    *,
    settings: Settings | None = None,
    job: Job | None = None,
    repository: Repository | None = None,
    store: Any = None,
    video: FakeVideo | None = None,
    media_runner: Any = None,
    stages: Any = None,
    models: Callable[[Job], Models] | None = None,
) -> Run:
    repository = repository or Repository(job or new_job())
    if store is None:
        store = Store()
        store.put_bytes(keys.source_key(JOB, "video/mp4"), b"an uploaded video", "video/mp4")
    queue = Queue()
    runner = worker.Runner(
        repo=repository,
        queue=queue,
        store=store,
        stages=stages or STAGES,
        context_factory=build_context(
            settings or fixture_settings(),
            store=store,
            repository=repository,
            media_runner=media_runner or FakeFFmpeg(video or recorded_video()),
            models=models,
        ),
        worker_id="w1",
        lease_s=300,
        heartbeat_s=60,
        max_attempts=3,
        sleep=lambda _s: None,
    )
    outcome = runner.handle(QueueMessage(JOB, 1, "h1", 1))
    return Run(outcome.value, repository, store, queue)


def without_evidence_ids(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: without_evidence_ids(v) for k, v in x.items() if k != "evidenceIds"}
    return [without_evidence_ids(v) for v in x] if isinstance(x, list) else x


def comparable(recipe: dict[str, Any]) -> dict[str, Any]:
    """For any job: without the time of writing, the evidence numbering, and the milk's note, which
    is worded by hand in the golden recipe."""
    own = recipe["jobId"].removeprefix("job_")
    out: dict[str, Any] = json.loads(json.dumps(without_evidence_ids(recipe)).replace(own, "JOB"))
    out["ingredients"][2].pop("notes")
    out.pop("createdAt")
    return out


# --- the contract ---------------------------------------------------------------------------------


def test_stages_are_the_contracts_in_order() -> None:
    assert [(name, status) for name, status, _ in STAGES] == [
        (StageName.NORMALIZE, JobStatus.TRANSCRIBING),
        (StageName.TRANSCRIBE, JobStatus.TRANSCRIBING),
        (StageName.FRAMES_COARSE, JobStatus.EXTRACTING),
        (StageName.FRAMES_DENSE, JobStatus.EXTRACTING),
        (StageName.SPEECH_NORMALIZE, JobStatus.ANALYZING),
        (StageName.VISION, JobStatus.ANALYZING),
        (StageName.ALIGN, JobStatus.ANALYZING),
        (StageName.SYNTHESIZE, JobStatus.ANALYZING),
        (StageName.VALIDATE, JobStatus.VALIDATING),
    ]
    assert [fn.__name__ for *_, fn in STAGES] == [f"run_{name.value}" for name in StageName]


# --- fixture mode ---------------------------------------------------------------------------------


def test_a_fixture_job_ends_in_the_golden_recipe(worker: Any) -> None:
    run = drive(worker)
    assert (run.outcome, run.job.status, run.job.error) == (
        "finished",
        JobStatus.NEEDS_REVIEW,
        None,
    )
    assert run.repository.moves == ["EXTRACTING", "ANALYZING", "VALIDATING", "NEEDS_REVIEW"]
    assert {i.state for i in run.job.stage_progress.values()} == {StageState.DONE}
    assert all(i.detail for i in run.job.stage_progress.values())
    assert run.queue.acked == ["h1"]
    assert comparable(run.recipe) == comparable(fixture("recipe_v1.json"))
    assert run.recipe["jobId"] == JOB


def test_the_accuracy_flags_do_not_change_a_replay(worker: Any) -> None:
    off = fixture_settings(align_mode="temporal", vision_strip=False, self_consistency_k=1)
    run = drive(worker, settings=off)
    assert comparable(run.recipe) == comparable(fixture("recipe_v1.json"))


def test_fixture_artifacts_belong_to_the_job_and_say_fixture(worker: Any) -> None:
    run = drive(worker)
    assert run.store.get_json(keys.transcript_key(JOB))["source"] == "fixture"
    frames = run.store.get_json(keys.frames_key(JOB))
    assert len(frames) == 39 and all(run.store.exists(f["s3Key"]) for f in frames)
    assert all(k.startswith(f"jobs/{JOB}/") for k in run.store.objects)
    metrics = run.store.get_json(keys.metrics_key(JOB))
    assert {s.value for s in StageName} <= set(json.loads(json.dumps(metrics))["stages"])


def test_a_silent_upload_still_replays_the_recording(worker: Any) -> None:
    run = drive(worker, video=recorded_video(audio_codec=None))
    assert not run.store.exists(keys.audio_key(JOB))
    assert comparable(run.recipe) == comparable(fixture("recipe_v1.json"))


def test_the_fixture_run_works_on_m4s_s3_store(
    worker: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="andaaz-test-bucket")
        store = S3ObjectStore(fixture_settings(), s3)
        upload = tmp_path / "upload.mp4"
        upload.write_bytes(b"an uploaded video")
        store.put_file(keys.source_key(JOB, "video/mp4"), upload, "video/mp4")
        run = drive(worker, store=store)
        assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
        assert comparable(run.recipe) == comparable(fixture("recipe_v1.json"))


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="needs ffmpeg"
)
def test_a_real_upload_goes_through_the_real_ffmpeg(worker: Any, tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    subprocess.run(  # noqa: S603 - fixed arguments
        [  # noqa: S607
            *("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=31"),
            *("-f", "lavfi", "-i", "sine=d=31", "-c:v", "libx264", "-preset", "ultrafast"),
            *("-pix_fmt", "yuv420p", "-c:a", "aac", str(clip)),
        ],
        check=True,
    )
    store = Store()
    store.put_file(keys.source_key(JOB, "video/mp4"), clip, "video/mp4")
    from backend.app.pipeline.media.ffmpeg import subprocess_runner

    run = drive(worker, store=store, media_runner=subprocess_runner)
    assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
    assert store.objects[keys.audio_key(JOB)].startswith(b"fLaC")


# --- the real media stages, as in aws mode --------------------------------------------------------


def test_all_nine_real_stages_run_with_injected_models(worker: Any) -> None:
    run = drive(worker, settings=aws_settings(), models=replays)
    assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
    assert run.store.get_json(keys.transcript_key(JOB))["source"] == "amazon-transcribe"
    coarse = run.store.get_json(keys.frames_coarse_key(JOB))
    assert coarse["durationS"] == 136.4
    assert [i["id"] for i in run.recipe["ingredients"]]


def test_aws_mode_obeys_the_flags(worker: Any) -> None:
    def shown(**flags: Any) -> int:
        seen: list[int] = []

        class Counting(FakeVision):
            def analyze_window(self, window: Any) -> Any:
                seen.append(len(window.frames))
                return super().analyze_window(window)

        made = Models(FakeTranscriber(), Counting(), FakeTextModel(), FakeEmbedder())
        drive(worker, settings=aws_settings(**flags), models=lambda _job: made)
        return max(seen)

    assert shown() == 1  # VISION_STRIP is off by default: one picture per window
    assert 1 < shown(vision_strip=True) <= 8
    assert 1 < shown(vision_strip=True, max_frames_per_call=3) <= 3


def test_a_video_without_sound_skips_transcribe_and_still_finishes(worker: Any) -> None:
    speaker = FakeTranscriber()
    silent = Models(speaker, FakeVision(), FakeTextModel(), FakeEmbedder())
    run = drive(
        worker,
        settings=aws_settings(),
        models=lambda _job: silent,
        video=recorded_video(audio_codec=None),
    )
    assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
    assert speaker.calls == []
    assert run.store.get_json(keys.transcript_key(JOB))["utterances"] == []


# --- resume, cancel, failure ----------------------------------------------------------------------


def test_a_second_worker_reuses_every_artifact(worker: Any) -> None:
    first = drive(worker)
    written = len(first.store.writes)
    again = Repository(new_job())
    again.recipes = first.repository.recipes
    second = drive(worker, repository=again, store=first.store)
    assert second.job.status is JobStatus.NEEDS_REVIEW, second.job.error
    assert len(second.repository.recipes[JOB]) == 1  # still only version 1
    rewritten = set(first.store.writes[written:])
    assert rewritten <= {keys.metrics_key(JOB)}


def test_stages_marked_done_are_not_called_again(worker: Any) -> None:
    first = drive(worker)
    info = {"state": "done", "startedAt": None, "finishedAt": None, "detail": None}
    progress = {**fixture("job_queued.json")["stageProgress"], "normalize": info}
    called: list[StageName] = []

    def spy(name: StageName, fn: Any) -> Any:
        def call(ctx: Any) -> Any:
            called.append(name)
            return fn(ctx)

        return call

    repository = Repository(new_job(stageProgress=progress))
    repository.recipes = first.repository.recipes
    drive(
        worker,
        repository=repository,
        store=first.store,
        stages=[(n, s, spy(n, fn)) for n, s, fn in STAGES],
    )
    assert StageName.NORMALIZE not in called and len(called) == 8


@pytest.mark.parametrize("stage", [StageName.SPEECH_NORMALIZE, StageName.SYNTHESIZE])
def test_a_job_cancelled_during_a_stage_ends_cancelled(worker: Any, stage: StageName) -> None:
    repository = Repository(new_job())

    def cancel_then(fn: Any) -> Any:
        def call(ctx: Any) -> Any:
            repository.transition(JOB, repository.job.status, JobStatus.CANCELLED)
            return fn(ctx)

        return call

    run = drive(
        worker,
        repository=repository,
        stages=[(n, s, cancel_then(fn) if n is stage else fn) for n, s, fn in STAGES],
    )
    assert (run.outcome, run.job.status, run.job.error) == ("cancelled", JobStatus.CANCELLED, None)
    assert run.repository.recipes == {}


def test_a_broken_upload_fails_the_job_with_the_contracts_code(
    worker: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="andaaz.job"):
        run = drive(worker, video=recorded_video(duration_s=5.0))
    assert (run.outcome, run.job.status) == ("failed", JobStatus.FAILED)
    error = run.job.error
    assert error is not None
    assert (error.code, error.stage, error.retryable) == (
        ErrorCode.MEDIA_TOO_SHORT,
        StageName.NORMALIZE,
        False,
    )
    assert run.job.stage_progress[StageName.NORMALIZE].state is StageState.FAILED


def test_no_consent_no_transcription(worker: Any) -> None:
    speaker = FakeTranscriber()
    job = new_job(consent={"given": False, "at": "2026-12-18T10:00:00Z", "version": "2026-12-v1"})
    run = drive(
        worker,
        job=job,
        models=lambda _job: Models(speaker, FakeVision(), FakeTextModel(), FakeEmbedder()),
    )
    assert run.job.status is JobStatus.FAILED and speaker.calls == []
    assert run.repository.recipes == {}


def test_the_details_of_an_error_go_to_the_log_and_not_to_the_user(
    worker: Any, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(FakeTranscriber):
        def start(self, job_id: str, media_key: str, language_hint: str) -> str:
            raise StageError("transcription_failed", False, "Sorry.", log_detail="start: Denied")

    with caplog.at_level(logging.INFO, logger="andaaz.job"):
        run = drive(
            worker,
            models=lambda _job: Models(Broken(), FakeVision(), FakeTextModel(), FakeEmbedder()),
        )
    assert run.job.error is not None and run.job.error.message == "Sorry."
    [record] = [r for r in caplog.records if r.msg == "stage error"]
    assert (record.stage, record.code, record.detail) == (  # type: ignore[attr-defined]
        "transcribe",
        "transcription_failed",
        "start: Denied",
    )


def test_an_unexpected_error_is_logged_by_type_only(
    worker: Any, caplog: pytest.LogCaptureFixture
) -> None:
    class Crashing(FakeEmbedder):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            raise LookupError(f"cannot embed {texts[0]}")

    with caplog.at_level(logging.INFO, logger="andaaz.job"):
        run = drive(
            worker,
            models=lambda _job: Models(
                FakeTranscriber(), FakeVision(), FakeTextModel(), Crashing()
            ),
        )
    error = run.job.error
    assert error is not None
    assert (error.code, error.stage) == (ErrorCode.INTERNAL_ERROR, StageName.ALIGN)
    raised = [r for r in caplog.records if r.msg == "stage raised"]
    assert [r.exc_class for r in raised] == ["LookupError"] * 3  # type: ignore[attr-defined]
    assert "cannot embed" not in " ".join(str(r.__dict__) for r in caplog.records)


def test_throttling_reaches_the_workers_retry_policy(worker: Any) -> None:
    class Busy(FakeTranscriber):
        left = 1

        def start(self, job_id: str, media_key: str, language_hint: str) -> str:
            if self.left:
                self.left -= 1
                raise ClientError({"Error": {"Code": "ThrottlingException"}}, "Start")
            return super().start(job_id, media_key, language_hint)

    busy = Busy()
    run = drive(
        worker, models=lambda _job: Models(busy, FakeVision(), FakeTextModel(), FakeEmbedder())
    )
    assert busy.left == 0 and run.job.status is JobStatus.NEEDS_REVIEW


# --- what the worker does with a result -----------------------------------------------------------


@pytest.fixture
def results(worker: Any) -> Iterator[list[ports.StageResult]]:
    kept: list[ports.StageResult] = []

    def keep(fn: Any) -> Any:
        def call(ctx: Any) -> Any:
            kept.append(fn(ctx))
            return kept[-1]

        return call

    stages = [(n, s, keep(fn)) for n, s, fn in STAGES]
    for settings, made in ((fixture_settings(), None), (aws_settings(), replays)):
        drive(worker, settings=settings, models=made, stages=stages)
    yield kept


def test_metrics_can_be_logged_by_the_worker(results: list[ports.StageResult]) -> None:
    """The runner logs ``latency_ms=…, artifacts=…, **metrics``: a metric with one of its own names,
    or a name ``logging`` keeps for itself, would crash the job after the work is done."""
    assert len(results) == 18
    taken = {"self", "msg", "latency_ms", "artifacts", "job_id", "stage", "message", "asctime"}
    taken |= set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)
    for result in results:
        assert not taken & set(result.metrics)
        assert all(type(v) is float for v in result.metrics.values())
        assert all(k.startswith(f"jobs/{JOB}/") for k in result.artifact_keys)


# --- aws mode, against a pretend AWS --------------------------------------------------------------


@pytest.fixture
def bedrock(monkeypatch: pytest.MonkeyPatch) -> Iterator[Bedrock]:
    with serve(monkeypatch) as server:
        yield server


def uploaded() -> Store:
    store = Store()
    store.put_bytes(keys.source_key(JOB, "video/mp4"), b"an uploaded video", "video/mp4")
    return store


def test_aws_mode_makes_the_same_recipe_through_the_real_clients(
    worker: Any, bedrock: Bedrock, caplog: pytest.LogCaptureFixture
) -> None:
    settings, store = aws_settings(model_client="converse"), uploaded()
    aws = PretendAws(store)
    bedrock.answers = [aws]
    with caplog.at_level(logging.INFO):
        run = drive(worker, settings=settings, store=store)
    assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
    expected = drive(worker, settings=settings, models=replays)
    assert comparable(run.recipe) == comparable(expected.recipe)

    # every call was counted, its tokens are in metrics.json, and the log has numbers only
    stages = run.store.get_json(keys.metrics_key(JOB))["stages"]
    roles = ("speech", "vision", "agent", "verifier")
    asked = {name: aws.asked.count(f"test-{name}") for name in roles}
    assert min(asked.values()) > 0
    tokens = {s: m["tokens_in"] for s, m in stages.items() if "tokens_in" in m}
    assert list(tokens) == ["speech_normalize", "vision", "synthesize", "validate"]
    assert tokens["vision"] == 1000.0 * asked["vision"]
    assert sum(tokens.values()) == 1000.0 * sum(asked.values())
    assert stages["vision"]["tokens_cache_read"] == 500.0 * asked["vision"]
    logged: Counter[str] = Counter()
    for record in caplog.records:
        if record.msg == "model calls":
            logged[record.__dict__["modelRole"]] += record.__dict__["calls"]
    assert logged == asked
    everything = " ".join(str(r.__dict__) for r in caplog.records)
    for item in (
        FakeTextModel()
        .structured(role="", system="", user="", schema=SpeechNormalizationOutput, effort="")
        .items
    ):  # type: ignore[attr-defined]
        assert item.text_original not in everything and item.translation_en not in everything


def test_the_tokens_of_a_failed_attempt_are_not_lost(worker: Any, bedrock: Bedrock) -> None:
    store = uploaded()
    aws, failures = PretendAws(store), [HttpError(400, "ModelErrorException")]

    def answer(asked: Asked) -> Any:
        if "test-vision" in asked.path and len(aws.asked) == 2 and failures:
            return failures.pop()
        return aws(asked)

    bedrock.answers = [answer]
    settings = aws_settings(model_client="converse", vision_concurrency=1)
    run = drive(worker, settings=settings, store=store)
    assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
    vision = run.store.get_json(keys.metrics_key(JOB))["stages"]["vision"]
    # the answers that had arrived were paid for once, and used
    assert vision["tokens_in"] == 1000.0 * aws.asked.count("test-vision")
    assert vision["calls_reused"] == 1.0


# --- configuration --------------------------------------------------------------------------------


def test_aws_mode_says_at_the_start_what_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "strands.models", None)
    with pytest.raises(RuntimeError, match="MODEL_CLIENT=converse"):
        build_context(
            aws_settings(model_client="strands"), store=Store(), repository=MemoryRecipes()
        )


@pytest.mark.parametrize(
    ("flag", "name"),
    [
        ({"sampling": "magic"}, "SAMPLING"),
        ({"align_mode": "magic"}, "ALIGN_MODE"),
        ({"calibration": True}, "CALIBRATION"),
    ],
)
def test_a_flag_that_asks_for_what_does_not_exist_stops_the_worker(
    flag: dict[str, Any], name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(isotonic, "MODELS", tmp_path)  # no curve was fitted
    with pytest.raises(ValueError, match=name):
        build_context(fixture_settings(**flag), store=Store(), repository=MemoryRecipes())


def test_the_flags_reach_the_stages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    curve = isotonic.Curve("vision", (0.0, 1.0), (0.0, 0.5), "test-vision", "v1", 9, 2)
    monkeypatch.setattr(isotonic, "MODELS", tmp_path)
    isotonic.save(curve)

    def context(**flags: Any) -> PipelineContext:
        settings = aws_settings(model_client="converse", **flags)
        make = build_context(settings, store=Store(), repository=MemoryRecipes())
        return make(new_job(), tmp_path, JobLogger(JOB), lambda: False)

    plain = context()
    assert plain.calibrate(0.8) == 0.8 and plain.vision_escalation is None
    assert plain.split_overflow is False
    flagged = context(
        calibration=True, escalation_enabled=True, escalation_model_id="test-escalation"
    )
    assert flagged.calibrate(0.8) == 0.4 and flagged.vision_escalation is not None
    with pytest.raises(ValueError, match="another vision model"):
        context(calibration=True, vision_model_id="test-newer-vision")


def test_a_replay_is_the_same_whatever_the_flags_say(worker: Any) -> None:
    odd = fixture_settings(
        sampling="coarse", escalation_enabled=True, escalation_model_id="test-escalation"
    )
    assert comparable(drive(worker, settings=odd).recipe) == comparable(drive(worker).recipe)


def test_the_settings_reach_the_stages(tmp_path: Path) -> None:
    settings = fixture_settings(max_llm_calls_per_job=2, max_vision_calls_per_job=3)
    make = build_context(settings, store=Store(), repository=MemoryRecipes())
    one, two = (make(new_job(), tmp_path, JobLogger(JOB), lambda: False) for _ in range(2))
    assert [one.budget.take("llm") for _ in range(3)] == [True, True, False]
    assert [one.budget.take("vision") for _ in range(4)] == [True, True, True, False]
    assert two.budget.take("llm")  # a budget, like the fakes and the metrics, is for one job
    assert one.vision is not two.vision and one.stage_metrics is not two.stage_metrics
