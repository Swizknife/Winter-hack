"""A live evaluation: the real pipeline, two judges and the evaluation's own embedder, on real AWS
(docs/EVALUATION.md §6).

Run by hand only. It costs money, and it sends the videos to Amazon Transcribe and Amazon Bedrock,
so every video needs its consent record. Everything that was paid for is recorded as soon as it
arrives, and all of it counts towards EVAL_BUDGET_USD: runs that failed, judges, retries. When the
budget is used up the run stops, and the next one goes on from the recordings.
"""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ValidationError
from ulid import ULID

from backend.app.adapters.aws.clients import client
from backend.app.adapters.factory import make_object_store
from backend.app.contracts.models import Job
from backend.app.contracts.ports import ObjectStore
from backend.app.core.logging import JobLogger
from backend.app.core.settings import PipelineMode, Settings
from backend.app.pipeline import keys
from backend.app.pipeline.agents.clients import ConverseClient, ModelClient
from backend.app.pipeline.agents.models import BedrockText, model_ids
from backend.app.pipeline.agents.ports import TextModel
from backend.app.pipeline.context import StageError
from backend.app.pipeline.fakes import MemoryRecipes
from backend.app.pipeline.media.ffmpeg import Runner as MediaRunner
from backend.app.pipeline.media.ffmpeg import subprocess_runner
from backend.app.pipeline.services import ModelsFor
from backend.app.pipeline.stages import STAGES, ContextFactory, build_context
from backend.app.pipeline.usage import UsageMeter, usage_metrics
from backend.app.workers.retry import STAGE_RETRIES, backoff_delay, classify
from backend.eval.cost import OPUS, total_usd
from backend.eval.dataset import Config, EvalError, load_consent
from backend.eval.judges.judge import ROLE, Judge
from backend.eval.recordings import EvalModels, RecordedEmbeddings, recorded_judge
from backend.eval.runners import CachedRunner, Results, results_of

# docs/COST_MODEL.md §4: the pipeline, and two judges with the embeddings.
USD_PER_VIDEO, USD_JUDGES_PER_VIDEO = 2.45, 0.21
VIDEOS = "eval/videos"  # in RECIPE_BUCKET; private, never in git
COHERE_BATCH, COHERE_DIMENSION = 96, 1024


# --- money ---------------------------------------------------------------------------------------


class BudgetReached(EvalError):
    pass


class Spend:
    """What this run has cost so far. Asked before every video and every call of a judge."""

    def __init__(self, cap_usd: float) -> None:
        self.cap_usd, self.usd = cap_usd, 0.0

    def add(self, usd: float) -> None:
        self.usd += usd

    def check(self, before: str) -> None:
        if self.usd >= self.cap_usd:
            raise BudgetReached(
                f"Spent ${self.usd:.2f} of EVAL_BUDGET_USD=${self.cap_usd:.2f}. Stopped before "
                f"{before}. What was paid for is recorded, so the next run goes on from here."
            )


def check_live(runs: int, graded: int, settings: Settings) -> None:
    """Refuses a live run that would break a rule of EVALUATION.md §5-§7. ``runs``: how many times
    the pipeline has to run. ``graded``: results that the judges read."""
    runtime, own = settings.embedding_model_id, settings.eval_embedding_model_id
    if not own or "cohere.embed" not in own:
        raise EvalError("EVAL_EMBEDDING_MODEL_ID must name a Cohere Embed model on Bedrock.")
    if runtime == own:
        raise EvalError("EVAL_EMBEDDING_MODEL_ID must differ from EMBEDDING_MODEL_ID.")
    estimate = runs * USD_PER_VIDEO + graded * USD_JUDGES_PER_VIDEO
    if estimate > settings.eval_budget_usd:
        raise EvalError(
            f"Estimated ${estimate:.2f} for {runs} pipeline runs and {graded} results to judge, "
            f"above EVAL_BUDGET_USD={settings.eval_budget_usd:g}."
        )


def retrying[T](fn: Callable[[], T], sleep: Callable[[float], None]) -> T:
    """The worker's retry policy (workers/retry.py), which is not imported whole because it knows
    ``StageError`` only by a stand-in of its own."""
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:
            again = exc.retryable if isinstance(exc, StageError) else classify(exc).retryable
            if not again or attempt >= STAGE_RETRIES:
                raise
            attempt += 1
            sleep(backoff_delay(attempt))


# --- the pipeline --------------------------------------------------------------------------------


class Level(StrEnum):
    """The effort levels of the API. ``Settings`` knows only the first three, because the others are
    to be tried here before the app may use them."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


def settings_for(config: Config, settings: Settings) -> Settings:
    """The app's settings with the options of a config in place of its flags."""
    p = config.pipeline
    try:
        efforts = {f"model_effort_{role}": Level(v) for role, v in p["effort"].items()}
    except ValueError:
        raise EvalError(f"Config {config.name}: an effort is one of {', '.join(Level)}") from None
    changed: dict[str, Any] = {
        "asr_correction": p["asr_correction"],
        "sampling": p["sampling"],
        "vision_strip": p["strip"],
        "vision_two_pass": p["two_pass"],
        "self_consistency_k": p["self_consistency_k"],
        "align_mode": p["align_mode"],
        "calibration": p["calibration"],
        "escalation_enabled": p["escalation"],
        **efforts,
        **{f"{role}_model_id": model_id for role, model_id in p["models"].items()},
    }
    unknown = set(changed) - set(Settings.model_fields)
    if unknown:
        raise EvalError(f"Config {config.name} names unknown roles: {', '.join(sorted(unknown))}")
    if p["escalation"] and not settings.escalation_model_id:
        raise EvalError(f"Config {config.name} needs ESCALATION_MODEL_ID.")
    return settings.model_copy(update=changed)


class LiveRunner:
    """Runs a video through all nine stages as a job of its own, and deletes the job's files. A
    result that was recorded with the same config and models is not paid for again."""

    def __init__(
        self,
        settings: Settings,
        store: ObjectStore,
        cache: CachedRunner,
        spend: Spend,
        *,
        root: Path,
        models: ModelsFor | None = None,
        media_runner: MediaRunner = subprocess_runner,
        sleep: Callable[[float], None] = time.sleep,
        fresh: bool = False,
    ) -> None:
        self._settings, self._store, self._cache, self._spend = settings, store, cache, spend
        self._root, self._models = root, models
        self._media_runner, self._sleep, self._fresh = media_runner, sleep, fresh
        self._factories: dict[str, ContextFactory] = {}
        self._made: set[Path] = set()

    def prepare(self, videos: Sequence[str], configs: Sequence[Config]) -> int:
        """Everything that can go wrong before any money is spent. Returns how many times the
        pipeline has to run."""
        needed = [(v, c) for c in configs for v in videos if not self._recorded(v, c)]
        for config in configs:
            self._factory(config)
        for video in dict.fromkeys(v for v, _ in needed):
            self._source(video)
        return len(needed)

    def run(self, video: str, config: Config) -> Results:
        if self._recorded(video, config):
            return self._cache.run(video, config)
        self._spend.check(video)
        results = self._pipeline(video, config)
        self._cache.save(video, config, results)
        self._made.add(self._cache.path(video, config))
        return results

    def _recorded(self, video: str, config: Config) -> bool:
        path = self._cache.path(video, config)
        if not path.is_file() or (self._fresh and path not in self._made):
            return False
        return self._cache.run(video, config).models == _models(
            settings_for(config, self._settings)
        )

    def _factory(self, config: Config) -> ContextFactory:
        if config.digest not in self._factories:
            settings = settings_for(config, self._settings)
            try:
                self._factories[config.digest] = build_context(
                    settings,
                    store=self._store,
                    repository=MemoryRecipes(),
                    models=self._models,
                    media_runner=self._media_runner,
                    split_overflow=config.pipeline["split_overflow"],
                )
            except (ValueError, RuntimeError) as exc:
                raise EvalError(f"Config {config.name}: {exc}") from exc
        return self._factories[config.digest]

    def _source(self, video: str) -> tuple[str, str]:
        for content_type, extension in keys.SOURCE_EXTENSIONS.items():
            key = f"{VIDEOS}/{video}.{extension}"
            if self._store.exists(key):
                return key, content_type
        raise EvalError(f"{video} is not in the bucket. Upload it as {VIDEOS}/{video}.mp4 or .mov.")

    def _pipeline(self, video: str, config: Config) -> Results:
        source, content_type = self._source(video)
        job = _job(load_consent(video, self._root), content_type)
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            ctx = self._factory(config)(job, work, JobLogger(job.id), lambda: False)
            finished = False
            try:
                self._store.download(source, work / "video")
                self._store.put_file(
                    keys.source_key(job.id, content_type), work / "video", content_type
                )
                for _name, _status, stage in STAGES:
                    retrying(partial(stage, ctx), self._sleep)
                recipes = ctx.repository
                assert isinstance(recipes, MemoryRecipes)  # noqa: S101 - given to build_context above
                results = results_of(job.id, self._store, recipes, _models(ctx.settings))
                finished = True
                return results
            finally:
                # A run that failed was paid for too. Without token counts, assume a usual video.
                left = {"unfinished": usage_metrics(ctx.usage.read())}
                usd = total_usd({"stages": {**ctx.stage_metrics, **left}})
                self._spend.add(usd if usd is not None else USD_PER_VIDEO if finished else 0.0)
                self._store.delete_prefix(f"jobs/{job.id}/")


def _models(settings: Settings) -> dict[str, str]:
    return {**model_ids(settings), "embedding": settings.embedding_model_id or ""}


def _job(consent: dict[str, Any], content_type: str) -> Job:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return Job.model_validate(
        {
            "id": f"job_{str(ULID()).lower()}",
            "status": "QUEUED",
            "stageProgress": {},
            "error": None,
            "attempts": 1,
            "createdAt": now,
            "updatedAt": now,
            "currentRecipeVersion": None,
            "consent": {
                "given": True,
                "at": f"{consent['date']}T00:00:00Z",
                "version": consent["consentVersion"],
            },
            "media": {
                "filename": "video",
                "contentType": content_type,
                "sizeBytes": 1,
                "durationS": None,
                "videoCodec": None,
                "audioCodec": None,
            },
        }
    )


# --- the graders ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class OneClient:
    """Judges always use Converse: it is the client that also reaches models that are not Claude."""

    client: ModelClient

    def for_role(self, role: str) -> ModelClient:
        return self.client


class PaidText:
    """A judge's model: retried when AWS is busy, stopped by the budget, and paid for. The second
    judge's price is not in COST_MODEL.md, so it counts at the price of Claude Opus 5.5, which is
    meant to be too much rather than too little."""

    def __init__(
        self,
        model: TextModel,
        meter: UsageMeter,
        spend: Spend,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._model, self._meter, self._spend, self._sleep = model, meter, spend, sleep

    def structured(
        self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str
    ) -> BaseModel:
        attempt = 0
        while True:
            self._spend.check("a judge's call")
            try:
                return self._model.structured(
                    role=role, system=system, user=user, schema=schema, effort=effort
                )
            except (ClientError, BotoCoreError, TimeoutError) as exc:
                if not classify(exc).retryable:
                    raise EvalError("AWS does not let this login use a judge's model.") from exc
                if attempt >= STAGE_RETRIES:
                    raise StageError("model_throttled", True, "The judge is busy.") from exc
                attempt += 1
                self._sleep(backoff_delay(attempt))
            finally:
                for usage in self._meter.empty().values():
                    self._spend.add(OPUS.of(usage))


class CohereEmbedder:
    """The evaluation's own embedder. It is never the one the pipeline aligns with, so the pipeline
    is not graded by its own idea of what is similar."""

    def __init__(
        self, bedrock_runtime: Any, model_id: str, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._client, self._model_id, self._sleep = bedrock_runtime, model_id, sleep

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = [[0.0] * COHERE_DIMENSION for _ in texts]  # for empty texts
        full = [i for i, text in enumerate(texts) if text.strip()]
        for start in range(0, len(full), COHERE_BATCH):
            batch = full[start : start + COHERE_BATCH]
            vectors = retrying(partial(self._embed, [texts[i] for i in batch]), self._sleep)
            for i, vector in zip(batch, vectors, strict=True):
                out[i] = vector
        return out

    def _embed(self, texts: list[str]) -> list[list[float]]:
        body = {
            "texts": texts,
            "input_type": "clustering",  # both sides are equals, there is no query
            "embedding_types": ["float"],
            "output_dimension": COHERE_DIMENSION,
        }
        response = self._client.invoke_model(
            modelId=self._model_id,
            body=json.dumps(body, ensure_ascii=False).encode(),
            contentType="application/json",
            accept="application/json",
        )
        found = json.loads(response["body"].read())["embeddings"]
        vectors = found["float"] if isinstance(found, dict) else found
        return [[float(x) for x in v] for v in vectors]


# --- putting it together -------------------------------------------------------------------------


def eval_models(settings: Settings, *, judges: bool) -> EvalModels:
    first, second = settings.judge_model_id, settings.judge_secondary_model_id
    if judges and not first:
        raise EvalError("JUDGE_MODEL_ID is not set. Set it, or leave the judges out: --no-judges")
    if judges and second and ("anthropic" in second or second == first):
        raise EvalError(
            "JUDGE_SECONDARY_MODEL_ID must be a model that is not Claude, so that one model family "
            "does not grade itself twice."
        )
    both = {"primary": first, "secondary": second} if judges else {}
    return EvalModels(
        settings.eval_embedding_model_id or "",
        {n: model_id for n, model_id in both.items() if model_id},
    )


def live_settings() -> Settings:
    try:
        settings = Settings()
    except ValidationError as exc:
        missing = "; ".join(str(e["msg"]) for e in exc.errors(include_input=False))
        raise EvalError(f"Live mode needs a complete .env: {missing}") from None
    if settings.pipeline_mode != PipelineMode.AWS:
        raise EvalError("Live mode needs PIPELINE_MODE=aws in .env.")
    return settings


def connect(
    settings: Settings,
    root: Path,
    cache: Path,
    videos: Sequence[str],
    configs: Sequence[Config],
    *,
    judges: bool = True,
    fresh: bool = False,
    store: ObjectStore | None = None,
    media_runner: MediaRunner = subprocess_runner,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[LiveRunner, RecordedEmbeddings, list[Judge], EvalModels, Spend]:
    """Everything a live run needs, checked before any money is spent."""
    graders = eval_models(settings, judges=judges)
    spend = Spend(settings.eval_budget_usd)
    runner = LiveRunner(
        settings,
        store or make_object_store(settings),
        CachedRunner(cache),
        spend,
        root=root,
        media_runner=media_runner,
        sleep=sleep,
        fresh=fresh,
    )
    runs = runner.prepare(videos, configs)
    check_live(runs, len(videos) * len(configs) if judges else 0, settings)
    runtime = client("bedrock-runtime", settings)
    made = []
    for name, model_id in graders.judges.items():
        meter = UsageMeter()
        text = BedrockText(
            OneClient(ConverseClient(runtime)),
            {ROLE: model_id},
            meter,
            limit=settings.max_output_tokens,
            plain=name == "secondary",
        )
        made.append(recorded_judge(name, model_id, PaidText(text, meter, spend, sleep), cache))
    embedder = CohereEmbedder(runtime, graders.embedding, sleep)
    graders.save(cache)
    return (
        runner,
        RecordedEmbeddings(cache, graders.embedding, embedder.embed_texts),
        made,
        graders,
        spend,
    )
