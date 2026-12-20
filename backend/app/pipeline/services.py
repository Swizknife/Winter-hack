"""The services of one job: the recorded ones of fixture mode, the AWS ones, or the local ones."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from backend.app.adapters.aws.clients import client
from backend.app.contracts.models import Job
from backend.app.contracts.ports import Embedder, ObjectStore, TextModel, Transcriber, VisionModel
from backend.app.core.settings import Settings
from backend.app.pipeline.agents.models import BedrockClients, BedrockText, model_ids
from backend.app.pipeline.agents.ollama import LocalClients, OllamaClient, check_models
from backend.app.pipeline.embeddings.local import OllamaEmbedder
from backend.app.pipeline.embeddings.nova import NovaEmbedder, space
from backend.app.pipeline.fakes import FakeEmbedder, FakeTextModel, FakeTranscriber, FakeVision
from backend.app.pipeline.speech.transcribe import AmazonTranscriber
from backend.app.pipeline.speech.whisper import WhisperTranscriber, whisper
from backend.app.pipeline.usage import UsageMeter
from backend.app.pipeline.validation.verifier import ESCALATION_EFFORT
from backend.app.pipeline.vision.analyze import ESCALATION_ROLE
from backend.app.pipeline.vision.bedrock_vision import BedrockVision, JobImages

REPLAY = "fixture"
OLLAMA = "ollama"  # MODEL_CLIENT


@dataclass(frozen=True)
class Models:
    """Everything that is a remote service in aws mode and a replay in fixture mode. ``usage``
    counts the tokens of their calls."""

    transcriber: Transcriber
    vision: VisionModel
    text_model: TextModel
    embedder: Embedder
    usage: UsageMeter = field(default_factory=UsageMeter)
    vision_escalation: VisionModel | None = None  # ESCALATION_ENABLED


ModelsFor = Callable[[Job], Models]


def fixture_models(_job: Job) -> Models:
    return Models(
        transcriber=FakeTranscriber(),
        vision=FakeVision(),
        text_model=FakeTextModel(),
        embedder=FakeEmbedder(),
    )


def aws_models(settings: Settings, store: ObjectStore, *, make_client: Any = client) -> ModelsFor:
    """The factory for aws mode. The clients are made here, once, when the worker starts, so a
    missing package or an unusable model ID stops it then and not in the middle of a job. Only what
    belongs to one job (its frames, its token counts) is made per job."""
    runtime = make_client("bedrock-runtime", settings)
    transcribe = make_client("transcribe", settings)
    clients, ids = BedrockClients(settings, runtime), model_ids(settings)
    embedding_model = settings.embedding_model_id or ""  # Settings insists on one in aws mode
    limit = settings.max_output_tokens

    def for_job(job: Job) -> Models:
        meter, images = UsageMeter(), JobImages(store)

        def vision(effort: str, role: str) -> BedrockVision:
            return BedrockVision(clients, ids, images, meter, effort=effort, limit=limit, role=role)

        return Models(
            transcriber=AmazonTranscriber(
                transcribe,
                store,
                bucket=settings.recipe_bucket,
                attempt=max(1, job.attempts),
                vocabulary_name=settings.transcribe_vocabulary_name,
            ),
            vision=vision(settings.model_effort_vision.value, "vision"),
            vision_escalation=(
                vision(ESCALATION_EFFORT, ESCALATION_ROLE) if ESCALATION_ROLE in ids else None
            ),
            text_model=BedrockText(clients, ids, meter, limit=limit),
            embedder=NovaEmbedder(runtime, embedding_model, images),
            usage=meter,
        )

    return for_job


def is_local(settings: Settings) -> bool:
    """MODEL_CLIENT=ollama: speech, pictures and text stay on this computer, and only storage, queue
    and database are AWS or LocalStack. PIPELINE_MODE stays ``aws``, which means "not a replay"."""
    return str(settings.model_client) == OLLAMA


def ollama_host(settings: Settings) -> str:
    return str(getattr(settings, "ollama_host", None) or "http://127.0.0.1:11434")


def whisper_model(settings: Settings) -> str:
    return str(getattr(settings, "whisper_model", None) or "small")


def local_models(settings: Settings, store: ObjectStore) -> ModelsFor:
    """The factory for local models. Like ``aws_models``, it finds out at the start of the worker
    what is missing."""
    host, ids = ollama_host(settings), model_ids(settings)
    embedding_model, limit = settings.embedding_model_id or "", settings.max_output_tokens
    check_models(host, [*ids.values(), embedding_model])
    import ollama  # type: ignore[import-not-found,unused-ignore]

    timeout = float(settings.model_timeout_s)
    clients = LocalClients(OllamaClient(host, timeout))
    transcriber = WhisperTranscriber(store, whisper(whisper_model(settings)))
    embedder = OllamaEmbedder(ollama.Client(host, timeout=timeout), embedding_model)

    def for_job(_job: Job) -> Models:
        meter, images = UsageMeter(), JobImages(store)

        def vision(effort: str, role: str) -> BedrockVision:
            return BedrockVision(clients, ids, images, meter, effort=effort, limit=limit, role=role)

        return Models(
            transcriber=transcriber,
            vision=vision(settings.model_effort_vision.value, "vision"),
            vision_escalation=(
                vision(ESCALATION_EFFORT, ESCALATION_ROLE) if ESCALATION_ROLE in ids else None
            ),
            text_model=BedrockText(clients, ids, meter, limit=limit),
            embedder=embedder,
            usage=meter,
        )

    return for_job


def answered_by(settings: Settings, *, replaying: bool) -> dict[str, str]:
    """Role → what answers it, for the keys of stored answers: after a change of model or of the
    vision effort, old answers are not used again. The effort of the text roles is part of each
    question."""
    ids = model_ids(settings)
    if replaying:
        return dict.fromkeys(("speech", "vision", "agent", "verifier"), REPLAY)
    if "vision" in ids:
        ids["vision"] += f"@{settings.model_effort_vision.value}"
    return ids


def embedding_space(settings: Settings, *, replaying: bool) -> str:
    """What the job's cached vectors were made with."""
    if replaying:
        return REPLAY
    model_id = settings.embedding_model_id or "unset"
    return f"{OLLAMA}/{model_id}" if is_local(settings) else space(model_id)
