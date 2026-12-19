"""Single source of configuration (AGENTS.md §3.6). Owner: M4.

Every environment variable in docs/ENVIRONMENT.md is a typed field here. No other module
reads os.environ. Use `get_settings()`; tests may build `Settings(...)` directly.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(StrEnum):
    DEV = "dev"
    DEMO = "demo"
    TEST = "test"


class QueueMode(StrEnum):
    SQS = "sqs"
    LOCAL = "local"


class PipelineMode(StrEnum):
    AWS = "aws"
    FIXTURE = "fixture"


class ModelClient(StrEnum):
    STRANDS = "strands"
    MANTLE = "mantle"
    CONVERSE = "converse"
    OLLAMA = "ollama"  # local models through Strands + Ollama, Whisper for speech (no AWS calls)


class Effort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", frozen=True
    )

    # Runtime & AWS
    env: Env = Env.DEV
    aws_region: str = "us-east-1"
    aws_profile: str | None = None
    recipe_bucket: str = ""
    jobs_table: str = ""
    jobs_queue_url: str | None = None
    jobs_dlq_url: str | None = None

    # Modes
    queue_mode: QueueMode = QueueMode.SQS
    pipeline_mode: PipelineMode = PipelineMode.AWS

    # Models
    speech_model_id: str | None = None
    vision_model_id: str | None = None
    agent_model_id: str | None = None
    verifier_model_id: str | None = None
    escalation_model_id: str | None = None
    escalation_enabled: bool = False
    embedding_model_id: str | None = None
    model_client: ModelClient = ModelClient.CONVERSE
    ollama_host: str = "http://127.0.0.1:11434"
    whisper_model: str = "small"
    model_effort_speech: Effort = Effort.MEDIUM
    model_effort_vision: Effort = Effort.HIGH
    model_effort_synthesis: Effort = Effort.HIGH
    model_effort_verifier: Effort = Effort.HIGH
    self_consistency_k: int = Field(default=3, ge=1, le=7)
    transcribe_vocabulary_name: str = "andaaz-cooking-hi"
    transcribe_timeout_s: int = Field(default=900, gt=0)

    # Limits
    max_upload_mb: int = Field(default=100, gt=0)
    min_duration_s: int = Field(default=30, gt=0)
    max_duration_s: int = Field(default=300, gt=0)
    max_vision_calls_per_job: int = Field(default=40, gt=0)
    max_frames_per_call: int = Field(default=8, gt=0)
    max_frames_total: int = Field(default=240, gt=0)
    max_llm_calls_per_job: int = Field(default=8, gt=0)
    max_output_tokens: int = Field(default=16000, gt=0)
    model_timeout_s: int = Field(default=120, gt=0)
    vision_concurrency: int = Field(default=3, gt=0)
    max_attempts: int = Field(default=3, ge=1, le=10)
    lease_s: int = Field(default=300, gt=0)
    heartbeat_s: int = Field(default=60, gt=0)
    rate_limit_jobs_per_hour: int = Field(default=10, gt=0)
    max_active_jobs_per_owner: int = Field(default=2, gt=0)

    # Retention & serving
    retention_days: int = Field(default=30, gt=0)
    presign_ttl_s: int = Field(default=600, gt=0, le=3600)
    app_origin: str = "http://localhost:5173"
    cookie_secure: bool = False
    log_level: str = "INFO"
    feedback_log: bool = False

    # Enhancement flags (M3; values defined in MODEL_STRATEGY.md)
    asr_correction: bool = False
    sampling: str | None = None
    vision_strip: bool = False
    vision_two_pass: bool = False
    align_mode: str | None = None
    calibration: bool = False

    # Eval only
    judge_model_id: str | None = None
    judge_secondary_model_id: str | None = None
    eval_embedding_model_id: str | None = None
    eval_budget_usd: float = Field(default=25, ge=0)

    @model_validator(mode="after")
    def _fail_fast(self) -> Settings:
        problems: list[str] = []
        if self.pipeline_mode is PipelineMode.AWS:
            for name in (
                "speech_model_id",
                "vision_model_id",
                "agent_model_id",
                "verifier_model_id",
                "embedding_model_id",
            ):
                if not getattr(self, name):
                    problems.append(f"{name.upper()} is required when PIPELINE_MODE=aws")
            if self.escalation_enabled and not self.escalation_model_id:
                problems.append("ESCALATION_MODEL_ID is required when ESCALATION_ENABLED=true")
        if self.queue_mode is QueueMode.SQS and not self.jobs_queue_url:
            problems.append("JOBS_QUEUE_URL is required when QUEUE_MODE=sqs")
        if (
            self.eval_embedding_model_id
            and self.eval_embedding_model_id == self.embedding_model_id
        ):
            problems.append("EVAL_EMBEDDING_MODEL_ID must differ from EMBEDDING_MODEL_ID")
        if self.min_duration_s >= self.max_duration_s:
            problems.append("MIN_DURATION_S must be less than MAX_DURATION_S")
        if self.heartbeat_s >= self.lease_s:
            problems.append("HEARTBEAT_S must be less than LEASE_S")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def table_name(self) -> str:
        return self.jobs_table or f"andaaz-{self.env.value}"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, loaded once from the environment and `.env`."""
    return Settings()
