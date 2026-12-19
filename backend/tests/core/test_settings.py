import pytest
from pydantic import ValidationError

from backend.app.core.settings import ModelClient, PipelineMode, QueueMode, Settings

MODELS = {
    "speech_model_id": "m",
    "vision_model_id": "m",
    "agent_model_id": "m",
    "verifier_model_id": "m",
    "embedding_model_id": "e1",
}


def local(**kw: object) -> Settings:
    base: dict[str, object] = {"pipeline_mode": "fixture", "queue_mode": "local", "_env_file": None}
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


def test_fixture_local_needs_no_aws_values() -> None:
    s = local()
    assert s.pipeline_mode is PipelineMode.FIXTURE and s.queue_mode is QueueMode.LOCAL
    assert s.table_name == "andaaz-dev"
    assert s.max_upload_bytes == 100 * 1024 * 1024


def test_aws_mode_requires_model_ids() -> None:
    with pytest.raises(ValidationError, match="VISION_MODEL_ID is required"):
        local(pipeline_mode="aws")
    assert local(pipeline_mode="aws", **MODELS).vision_model_id == "m"


def test_sqs_mode_requires_queue_url() -> None:
    with pytest.raises(ValidationError, match="JOBS_QUEUE_URL"):
        local(queue_mode="sqs")


def test_eval_embedding_must_differ() -> None:
    with pytest.raises(ValidationError, match="must differ"):
        local(pipeline_mode="aws", eval_embedding_model_id="e1", **MODELS)


def test_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ATTEMPTS", "5")
    monkeypatch.setenv("APP_ORIGIN", "http://localhost:8080")
    s = local()
    assert s.max_attempts == 5 and s.app_origin == "http://localhost:8080"


def test_bad_bounds_fail() -> None:
    with pytest.raises(ValidationError):
        local(min_duration_s=300, max_duration_s=30)
    with pytest.raises(ValidationError):
        local(heartbeat_s=400, lease_s=300)


def test_local_ai_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in {
        "PIPELINE_MODE": "aws",
        "MODEL_CLIENT": "ollama",
        "OLLAMA_HOST": "http://host.docker.internal:11434",
        "WHISPER_MODEL": "small",
        "SPEECH_MODEL_ID": "qwen2.5vl:3b",
        "VISION_MODEL_ID": "qwen2.5vl:3b",
        "AGENT_MODEL_ID": "qwen2.5vl:3b",
        "VERIFIER_MODEL_ID": "qwen2.5vl:3b",
        "EMBEDDING_MODEL_ID": "nomic-embed-text",
        "QUEUE_MODE": "local",
    }.items():
        monkeypatch.setenv(k, v)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.model_client is ModelClient.OLLAMA
    assert s.ollama_host == "http://host.docker.internal:11434"
    assert s.whisper_model == "small"
