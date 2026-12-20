"""The ``TextModel`` port on Amazon Bedrock, and the choice of client (docs/MODEL_STRATEGY.md §1,
§2). Which model answers a role is configuration; nothing in the stages names a model."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from pydantic import BaseModel

from backend.app.adapters.aws.clients import client as aws_client
from backend.app.core.settings import ModelClient as ClientName
from backend.app.core.settings import Settings
from backend.app.pipeline.agents.clients import (
    ConverseClient,
    MantleClient,
    ModelClient,
    Question,
    StrandsClient,
    answer,
)
from backend.app.pipeline.config import MAX_TOKENS
from backend.app.pipeline.usage import ESCALATION, UsageMeter


def model_ids(settings: Settings) -> dict[str, str]:
    """Role → model ID. The names ending in ``_escalation`` are there only when ESCALATION_ENABLED
    is on."""
    ids = {
        "speech": settings.speech_model_id,
        "vision": settings.vision_model_id,
        "agent": settings.agent_model_id,
        "verifier": settings.verifier_model_id,
    }
    if settings.escalation_enabled:
        ids |= {f"{r}{ESCALATION}": settings.escalation_model_id for r in ("vision", "verifier")}
    return {role: model_id for role, model_id in ids.items() if model_id}


def max_tokens(role: str, limit: int) -> int:
    """The output cap of a role's calls: its own, and never above MAX_OUTPUT_TOKENS. Thinking counts
    towards it."""
    return min(MAX_TOKENS[role.removesuffix(ESCALATION)], limit)


class Clients(Protocol):
    """Which client reaches a role's model."""

    def for_role(self, role: str) -> ModelClient: ...


class BedrockClients:
    """MODEL_CLIENT's client for every role but the escalation ones: Claude Fable 5.2 is only on
    ``bedrock-runtime``, so those always use Converse. Made once per worker; safe to share."""

    def __init__(self, settings: Settings, bedrock_runtime: Any = None) -> None:
        where = (settings.aws_region, settings.aws_profile, float(settings.model_timeout_s))
        self._converse = ConverseClient(bedrock_runtime or aws_client("bedrock-runtime", settings))
        self._main: ModelClient = self._converse
        if settings.model_client == ClientName.MANTLE:
            for role, model_id in model_ids(settings).items():
                if not (model_id.startswith("anthropic.") or role.endswith(ESCALATION)):
                    raise ValueError(
                        "MODEL_CLIENT=mantle needs model IDs that begin with 'anthropic.', and the "
                        f"one for {role} does not. The 'global.' and 'us.' forms are for converse."
                    )
            self._main = MantleClient.create(*where)
        elif settings.model_client == ClientName.STRANDS:
            self._main = StrandsClient.create(*where)

    def for_role(self, role: str) -> ModelClient:
        return self._converse if role.endswith(ESCALATION) else self._main


class BedrockText:
    """``TextModel``: one question, one answer, no memory between calls."""

    def __init__(
        self,
        clients: Clients,
        models: Mapping[str, str],
        meter: UsageMeter,
        *,
        limit: int,
        plain: bool = False,
    ) -> None:
        """``plain``: the models are not Claude (the evaluation's second judge)."""
        self._clients, self._models, self._meter = clients, models, meter
        self._limit, self._plain = limit, plain

    def structured(
        self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str
    ) -> BaseModel:
        question = Question(
            model_id=self._models[role],
            system=system,
            parts=[user],
            schema=schema,
            effort=effort,
            max_tokens=max_tokens(role, self._limit),
            plain=self._plain,
        )
        return answer(self._clients.for_role(role), question, schema, role=role, meter=self._meter)
