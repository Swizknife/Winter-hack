"""The seam between the pipeline (M3) and the worker (M4): ``STAGES`` and ``build_context``.

INTEGRATION_CONTRACT §8.2. The worker calls ``build_context(settings)`` once at start, gets a
factory, and calls that factory once per job. Each ``run_*`` below only hands the context to the
stage that does the work and turns its ``StageOutcome`` into the contract's ``StageResult``.

``PIPELINE_MODE=fixture`` replays the recorded gajar ka halwa run for every job: the uploaded video
is still checked and converted by ffmpeg, but the transcript, the frames and every model answer are
the recorded ones. ``PIPELINE_MODE=aws`` needs the Bedrock adapters, which are written after the G1
model check; until then ``build_context`` refuses to start rather than pretend.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from backend.app.adapters.factory import make_object_store
from backend.app.contracts.enums import JobStatus, StageName
from backend.app.contracts.models import Job
from backend.app.contracts.ports import (
    Embedder,
    ObjectStore,
    StageContext,
    StageResult,
    TextModel,
    Transcriber,
    VisionModel,
)
from backend.app.core.logging import JobLogger
from backend.app.core.settings import PipelineMode, Settings
from backend.app.pipeline.agents.synthesize import synthesize_job_recipe
from backend.app.pipeline.alignment.stage import align_job_evidence
from backend.app.pipeline.context import CallBudget, StageError, StageOutcome
from backend.app.pipeline.fakes import (
    FakeEmbedder,
    FakeTextModel,
    FakeTranscriber,
    FakeVision,
    FixtureFrames,
)
from backend.app.pipeline.keys import audio_key
from backend.app.pipeline.media.ffmpeg import Runner, subprocess_runner
from backend.app.pipeline.media.frames import extract_coarse_frames, extract_dense_frames
from backend.app.pipeline.media.normalize import normalize_job_media
from backend.app.pipeline.speech.normalize_llm import normalize_job_speech
from backend.app.pipeline.speech.transcribe import transcribe_job_audio
from backend.app.pipeline.validation.ports import RecipeRepository
from backend.app.pipeline.validation.stage import validate_job_recipe
from backend.app.pipeline.vision.analyze import analyze_job_vision


@dataclass(frozen=True)
class Models:
    """Everything that is a remote service in aws mode and a replay in fixture mode."""

    transcriber: Transcriber
    vision: VisionModel
    text_model: TextModel
    embedder: Embedder


@dataclass(frozen=True)
class PipelineContext(StageContext):
    """The contract's ``StageContext`` plus what the stages need and the contract leaves out.

    ``repository``: ``validate`` stores the recipe through it (§8.2 rule 4).
    ``replay``: set in fixture mode only. ``stage_metrics``: what each stage of this run reported,
    for the job's ``metrics.json``.
    """

    repository: RecipeRepository
    replay: FixtureFrames | None = None
    media_runner: Runner = subprocess_runner
    stage_metrics: dict[str, dict[str, float]] = field(default_factory=dict)


# The recording was made with these on, so a replay uses them whatever the flags say. With other
# values the recorded answers would not fit the questions.
RECORDED_WITH = {
    "asr_correction": True,
    "vision_two_pass": True,
    "vision_strip": True,
    "align_mode": "hybrid",
}

ContextFactory = Callable[[Job, Path, JobLogger, Callable[[], bool]], PipelineContext]
StageFn = Callable[[PipelineContext], StageResult]


def _finish(
    ctx: PipelineContext, stage: StageName, work: Callable[[], StageOutcome]
) -> StageResult:
    """Run one stage. Errors go on to the worker, which owns retries and the job's status; only
    their sanitized detail, or the type of an unexpected one, is logged here."""
    try:
        outcome = work()
    except StageError as err:
        if err.log_detail:
            ctx.log.bind(stage.value).warning(
                "stage error", code=err.code.value, detail=err.log_detail
            )
        raise
    except Exception as exc:
        ctx.log.bind(stage.value).warning("stage raised", exc_class=type(exc).__name__)
        raise
    ctx.stage_metrics[stage.value] = dict(outcome.metrics)
    return StageResult(
        stage=stage,
        artifact_keys=list(outcome.artifact_keys),
        detail=outcome.detail,
        metrics=dict(outcome.metrics),
    )


def run_normalize(ctx: PipelineContext) -> StageResult:
    return _finish(
        ctx,
        StageName.NORMALIZE,
        lambda: normalize_job_media(
            ctx.job.id,
            store=ctx.store,
            workdir=ctx.workdir,
            content_type=ctx.job.media.content_type,
            runner=ctx.media_runner,
            min_duration_s=ctx.settings.min_duration_s,
            max_duration_s=ctx.settings.max_duration_s,
            cancelled=ctx.cancelled,
        ),
    )


def run_transcribe(ctx: PipelineContext) -> StageResult:
    replaying = ctx.replay is not None
    return _finish(
        ctx,
        StageName.TRANSCRIBE,
        lambda: transcribe_job_audio(
            ctx.job.id,
            transcriber=ctx.transcriber,
            store=ctx.store,
            language_hint=ctx.job.language_hint,
            consent_given=ctx.job.consent.given,
            # normalize writes audio.flac only when the video has sound. A replay always has it.
            has_audio=replaying or ctx.store.exists(audio_key(ctx.job.id)),
            source="fixture" if replaying else "amazon-transcribe",
            timeout_s=ctx.settings.transcribe_timeout_s,
            cancelled=ctx.cancelled,
        ),
    )


def run_frames_coarse(ctx: PipelineContext) -> StageResult:
    def work() -> StageOutcome:
        if ctx.replay is not None:
            return ctx.replay.coarse(ctx.job.id, ctx.store)
        return extract_coarse_frames(
            ctx.job.id,
            store=ctx.store,
            workdir=ctx.workdir,
            runner=ctx.media_runner,
            cancelled=ctx.cancelled,
        )

    return _finish(ctx, StageName.FRAMES_COARSE, work)


def run_frames_dense(ctx: PipelineContext) -> StageResult:
    def work() -> StageOutcome:
        if ctx.replay is not None:
            return ctx.replay.dense(ctx.job.id, ctx.store)
        return extract_dense_frames(
            ctx.job.id,
            store=ctx.store,
            workdir=ctx.workdir,
            runner=ctx.media_runner,
            max_frames_total=ctx.settings.max_frames_total,
            cancelled=ctx.cancelled,
        )

    return _finish(ctx, StageName.FRAMES_DENSE, work)


def run_speech_normalize(ctx: PipelineContext) -> StageResult:
    return _finish(
        ctx,
        StageName.SPEECH_NORMALIZE,
        lambda: normalize_job_speech(
            ctx.job.id,
            store=ctx.store,
            text_model=ctx.text_model,
            budget=ctx.budget,
            asr_correction=ctx.settings.asr_correction,
            effort=ctx.settings.model_effort_speech.value,
            cancelled=ctx.cancelled,
        ),
    )


def run_vision(ctx: PipelineContext) -> StageResult:
    return _finish(
        ctx,
        StageName.VISION,
        lambda: analyze_job_vision(
            ctx.job.id,
            store=ctx.store,
            vision=ctx.vision,
            budget=ctx.budget,
            two_pass=ctx.settings.vision_two_pass,
            strip=ctx.settings.vision_strip,
            self_consistency_k=ctx.settings.self_consistency_k,
            max_frames=ctx.settings.max_frames_per_call,
            concurrency=ctx.settings.vision_concurrency,
            # The recorded answers cover every frame, so a replay shows every frame.
            split_overflow=ctx.replay is not None,
            cancelled=ctx.cancelled,
        ),
    )


def run_align(ctx: PipelineContext) -> StageResult:
    return _finish(
        ctx,
        StageName.ALIGN,
        lambda: align_job_evidence(
            ctx.job.id,
            store=ctx.store,
            embedder=ctx.embedder,
            embedding_model_id=ctx.settings.embedding_model_id or "fixture",
            workdir=ctx.workdir,
            mode=_align_mode(ctx.settings),
            cancelled=ctx.cancelled,
        ),
    )


def run_synthesize(ctx: PipelineContext) -> StageResult:
    return _finish(
        ctx,
        StageName.SYNTHESIZE,
        lambda: synthesize_job_recipe(
            ctx.job.id,
            store=ctx.store,
            text_model=ctx.text_model,
            budget=ctx.budget,
            effort=ctx.settings.model_effort_synthesis.value,
            cancelled=ctx.cancelled,
        ),
    )


def run_validate(ctx: PipelineContext) -> StageResult:
    """Writes Recipe v1. ``metrics["needs_review"]`` is the final-status hint: 0 means READY."""
    return _finish(
        ctx,
        StageName.VALIDATE,
        lambda: validate_job_recipe(
            ctx.job.id,
            store=ctx.store,
            repository=ctx.repository,
            text_model=ctx.text_model,
            budget=ctx.budget,
            verifier_effort=ctx.settings.model_effort_verifier.value,
            synthesis_effort=ctx.settings.model_effort_synthesis.value,
            stage_metrics=ctx.stage_metrics,
            cancelled=ctx.cancelled,
        ),
    )


STAGES: list[tuple[StageName, JobStatus, StageFn]] = [
    (StageName.NORMALIZE, JobStatus.TRANSCRIBING, run_normalize),
    (StageName.TRANSCRIBE, JobStatus.TRANSCRIBING, run_transcribe),
    (StageName.FRAMES_COARSE, JobStatus.EXTRACTING, run_frames_coarse),  # parallel to transcribe
    (StageName.FRAMES_DENSE, JobStatus.EXTRACTING, run_frames_dense),
    (StageName.SPEECH_NORMALIZE, JobStatus.ANALYZING, run_speech_normalize),
    (StageName.VISION, JobStatus.ANALYZING, run_vision),
    (StageName.ALIGN, JobStatus.ANALYZING, run_align),
    (StageName.SYNTHESIZE, JobStatus.ANALYZING, run_synthesize),
    (StageName.VALIDATE, JobStatus.VALIDATING, run_validate),
]


def _align_mode(settings: Settings) -> Literal["hybrid", "temporal"]:
    mode = settings.align_mode or "hybrid"
    if mode not in ("hybrid", "temporal"):
        raise ValueError("ALIGN_MODE must be hybrid or temporal")
    return cast(Literal["hybrid", "temporal"], mode)


def _check_flags(settings: Settings) -> None:
    """A flag that asks for something that does not exist yet stops the worker at start. Ignoring it
    would make an A/B comparison report a difference that was never there."""
    _align_mode(settings)
    if settings.sampling not in (None, "event"):
        raise ValueError("SAMPLING: only event sampling is built (leave it empty or set event)")
    if settings.calibration:
        raise ValueError("CALIBRATION needs curves fitted on labelled dev videos; none exist yet")


def _fixture_models(_job: Job) -> Models:
    return Models(
        transcriber=FakeTranscriber(),
        vision=FakeVision(),
        text_model=FakeTextModel(),
        embedder=FakeEmbedder(),
    )


def _make_repository(settings: Settings) -> RecipeRepository:
    from backend.app.repositories.jobs import (  # type: ignore[import-not-found,unused-ignore]
        make_job_repository,
    )

    return cast(RecipeRepository, make_job_repository(settings))


def build_context(
    settings: Settings,
    *,
    models: Callable[[Job], Models] | None = None,
    store: ObjectStore | None = None,
    repository: RecipeRepository | None = None,
    media_runner: Runner = subprocess_runner,
) -> ContextFactory:
    """The per-job context factory the worker's Runner takes. Only ``settings`` is needed; the other
    arguments replace a part, for tests and for the aws adapters.

    Everything that can be wrong with the configuration is raised here, when the worker starts, and
    not in the middle of somebody's job.
    """
    _check_flags(settings)
    replay: FixtureFrames | None = None
    if settings.pipeline_mode is PipelineMode.FIXTURE:
        try:
            replay = FixtureFrames()
        except FileNotFoundError:
            raise RuntimeError(
                "PIPELINE_MODE=fixture needs contracts/fixtures/gajar_ka_halwa next to backend/"
            ) from None
        models = models or _fixture_models
        settings = settings.model_copy(update=RECORDED_WITH)
    if models is None:
        raise RuntimeError(
            "PIPELINE_MODE=aws is not ready: the Bedrock vision, text and embedding adapters are "
            "written after the G1 model check. Use PIPELINE_MODE=fixture until then."
        )
    make_models = models
    objects = store if store is not None else make_object_store(settings)
    recipes = repository if repository is not None else _make_repository(settings)

    def for_job(
        job: Job, workdir: Path, log: JobLogger, cancelled: Callable[[], bool]
    ) -> PipelineContext:
        made = make_models(job)
        return PipelineContext(
            job=job,
            store=objects,
            transcriber=made.transcriber,
            vision=made.vision,
            text_model=made.text_model,
            embedder=made.embedder,
            settings=settings,
            workdir=workdir,
            budget=CallBudget(
                max_llm_calls=settings.max_llm_calls_per_job,
                max_vision_calls=settings.max_vision_calls_per_job,
                max_output_tokens=settings.max_output_tokens,
            ),
            log=log,
            cancelled=cancelled,
            repository=recipes,
            replay=replay,
            media_runner=media_runner,
        )

    return for_job
