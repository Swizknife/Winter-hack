"""The seam between the pipeline (M3) and the worker (M4): ``STAGES`` and ``build_context``.

INTEGRATION_CONTRACT §8.2. The worker calls ``build_context(settings)`` once at start, gets a
factory, and calls that factory once per job. Each ``run_*`` below only hands the context to the
stage that does the work and turns its ``StageOutcome`` into the contract's ``StageResult``.

``PIPELINE_MODE=fixture`` replays the recorded gajar ka halwa run for every job: the uploaded video
is still checked and converted by ffmpeg, but the transcript, the frames and every model answer are
the recorded ones. ``PIPELINE_MODE=aws`` calls Transcribe and Bedrock (services.py).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from backend.app.adapters.factory import make_object_store
from backend.app.contracts.enums import JobStatus, StageName
from backend.app.contracts.models import Job
from backend.app.contracts.ports import ObjectStore, StageContext, StageResult, VisionModel
from backend.app.core.logging import JobLogger
from backend.app.core.settings import PipelineMode, Settings
from backend.app.pipeline.agents.synthesize import synthesize_job_recipe
from backend.app.pipeline.alignment.stage import align_job_evidence
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.calibration.isotonic import load as load_curve
from backend.app.pipeline.config import PROMPT_VERSION
from backend.app.pipeline.context import CallBudget, StageError, StageOutcome, require_consent
from backend.app.pipeline.fakes import FixtureFrames
from backend.app.pipeline.keys import audio_key
from backend.app.pipeline.media.ffmpeg import Runner, subprocess_runner
from backend.app.pipeline.media.frames import extract_coarse_frames, extract_dense_frames
from backend.app.pipeline.media.normalize import normalize_job_media
from backend.app.pipeline.services import (
    Models,
    ModelsFor,
    answered_by,
    aws_models,
    embedding_space,
    fixture_models,
    is_local,
    local_models,
)
from backend.app.pipeline.speech.normalize_llm import normalize_job_speech
from backend.app.pipeline.speech.transcribe import transcribe_job_audio
from backend.app.pipeline.usage import UsageMeter, usage_metrics
from backend.app.pipeline.validation.ports import RecipeRepository
from backend.app.pipeline.validation.stage import validate_job_recipe
from backend.app.pipeline.vision.analyze import analyze_job_vision
from backend.app.pipeline.vision.consistency import Calibrate, identity

__all__ = ["STAGES", "Models", "PipelineContext", "build_context"]


@dataclass(frozen=True)
class PipelineContext(StageContext):
    """The contract's ``StageContext`` plus what the stages need and the contract leaves out.

    ``repository``: ``validate`` stores the recipe through it (§8.2 rule 4).
    ``replay``: set in fixture mode only. ``stage_metrics``: what each stage of this run reported,
    for the job's ``metrics.json``. ``usage``: the tokens its model calls used. ``calibrate``: the
    fitted curve, with CALIBRATION on. ``vision_escalation``: the stronger model, with
    ESCALATION_ENABLED on. ``split_overflow``: show every frame of a long window (vision/windows.py;
    it has no environment variable, so only a replay and the evaluation turn it on).
    """

    repository: RecipeRepository
    usage: UsageMeter = field(default_factory=UsageMeter)
    replay: FixtureFrames | None = None
    media_runner: Runner = subprocess_runner
    stage_metrics: dict[str, dict[str, float]] = field(default_factory=dict)
    calibrate: Calibrate = identity
    vision_escalation: VisionModel | None = None
    split_overflow: bool = False

    def answers(self) -> SavedAnswers:
        """What the models already answered for this job."""
        replaying = self.replay is not None
        return SavedAnswers(
            self.store, self.job.id, answered_by(self.settings, replaying=replaying)
        )


# The recording was made with these on, so a replay uses them whatever the flags say. With other
# values the recorded answers would not fit the questions.
RECORDED_WITH = {
    "asr_correction": True,
    "vision_two_pass": True,
    "vision_strip": True,
    "align_mode": "hybrid",
    "sampling": "event",
    "calibration": False,
    "escalation_enabled": False,
}

ContextFactory = Callable[[Job, Path, JobLogger, Callable[[], bool]], PipelineContext]
StageFn = Callable[[PipelineContext], StageResult]


def _finish(
    ctx: PipelineContext,
    stage: StageName,
    work: Callable[[], StageOutcome],
    *,
    sends: bool = False,
) -> StageResult:
    """Run one stage. Errors go on to the worker, which owns retries and the job's status; only
    their sanitized detail, or the type of an unexpected one, is logged here. ``sends``: the stage
    sends something of the video to a model, which needs the user's consent."""
    log = ctx.log.bind(stage.value)
    try:
        if sends:
            require_consent(ctx.job.consent.given)
        outcome = work()
    except StageError as err:
        if err.log_detail:
            log.warning("stage error", code=err.code.value, detail=err.log_detail)
        raise
    except Exception as exc:
        log.warning("stage raised", exc_class=type(exc).__name__)
        raise
    used = ctx.usage.empty()
    for role, u in used.items():
        log.info(
            "model calls",
            modelRole=role,
            promptVersion=PROMPT_VERSION,
            calls=u.calls,
            tokens_in=u.tokens_in,
            tokens_out=u.tokens_out,
            tokens_cache_read=u.cache_read,
        )
    metrics = {**outcome.metrics, **usage_metrics(used)}
    ctx.stage_metrics[stage.value] = metrics
    return StageResult(
        stage=stage,
        artifact_keys=list(outcome.artifact_keys),
        detail=outcome.detail,
        metrics=dict(metrics),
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
            events=_event_sampling(ctx.settings),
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
            events=_event_sampling(ctx.settings),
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
            answers=ctx.answers(),
            cancelled=ctx.cancelled,
        ),
        sends=True,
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
            split_overflow=ctx.split_overflow,
            calibrate=ctx.calibrate,
            escalation=ctx.vision_escalation,
            answers=ctx.answers(),
            cancelled=ctx.cancelled,
        ),
        sends=True,
    )


def run_align(ctx: PipelineContext) -> StageResult:
    return _finish(
        ctx,
        StageName.ALIGN,
        lambda: align_job_evidence(
            ctx.job.id,
            store=ctx.store,
            embedder=ctx.embedder,
            embedding_model_id=embedding_space(ctx.settings, replaying=ctx.replay is not None),
            workdir=ctx.workdir,
            mode=_align_mode(ctx.settings),
            pictures=ctx.replay is not None or not is_local(ctx.settings),
            cancelled=ctx.cancelled,
        ),
        sends=True,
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
            answers=ctx.answers(),
            cancelled=ctx.cancelled,
        ),
        sends=True,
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
            escalate=ctx.settings.escalation_enabled,
            stage_metrics=ctx.stage_metrics,
            answers=ctx.answers(),
            usage=lambda: usage_metrics(ctx.usage.read()),
            cancelled=ctx.cancelled,
        ),
        sends=True,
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


def _event_sampling(settings: Settings) -> bool:
    if settings.sampling not in (None, "event", "coarse"):
        raise ValueError("SAMPLING must be event (the default) or coarse")
    return settings.sampling != "coarse"


def _calibration(settings: Settings) -> Calibrate:
    if not settings.calibration:
        return identity
    try:
        curve = load_curve("vision")
    except FileNotFoundError:
        raise ValueError(
            "CALIBRATION needs a curve fitted on the labelled dev videos, and there is none yet "
            "(python -m backend.eval.fit_calibration)"
        ) from None
    if (curve.model_id, curve.prompt_version) != (settings.vision_model_id, PROMPT_VERSION):
        raise ValueError("CALIBRATION: the curve was fitted with another vision model or prompt")
    return curve


def _make_repository(settings: Settings) -> RecipeRepository:
    from backend.app.repositories.jobs import (  # type: ignore[import-not-found,unused-ignore]
        make_job_repository,
    )

    return cast(RecipeRepository, make_job_repository(settings))


def build_context(
    settings: Settings,
    *,
    models: ModelsFor | None = None,
    store: ObjectStore | None = None,
    repository: RecipeRepository | None = None,
    media_runner: Runner = subprocess_runner,
    split_overflow: bool = False,
) -> ContextFactory:
    """The per-job context factory the worker's Runner takes. Only ``settings`` is needed; the other
    arguments replace a part, for tests and the evaluation.

    Everything that can be wrong with the configuration is raised here, when the worker starts, and
    not in the middle of somebody's job.
    """
    # A flag that asks for something that does not exist stops the worker at the start. Ignoring it
    # would make an A/B comparison report a difference that was never there.
    _align_mode(settings)
    _event_sampling(settings)
    calibrate = _calibration(settings)
    replay: FixtureFrames | None = None
    if settings.pipeline_mode is PipelineMode.FIXTURE:
        try:
            replay = FixtureFrames()
        except FileNotFoundError:
            raise RuntimeError(
                "PIPELINE_MODE=fixture needs contracts/fixtures/gajar_ka_halwa next to backend/"
            ) from None
        models = models or fixture_models
        settings = settings.model_copy(update=RECORDED_WITH)
    objects = store if store is not None else make_object_store(settings)
    if models is None:
        models = (local_models if is_local(settings) else aws_models)(settings, objects)
    make_models = models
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
            usage=made.usage,
            calibrate=calibrate,
            vision_escalation=made.vision_escalation,
            # The recorded answers cover every frame, so a replay shows every frame.
            split_overflow=split_overflow or replay is not None,
            replay=replay,
            media_runner=media_runner,
        )

    return for_job
