"""One question to one model that runs on this computer, over Strands Agents and Ollama
(``MODEL_CLIENT=ollama``). Nothing leaves the computer and nothing costs money.

The model is made to answer in the shape of the schema by Ollama itself (its ``format`` field). The
structured output of a Strands ``Agent`` is not used, because it needs a model that can call tools,
and the small vision models cannot.

Two things differ from a model in the cloud:
- Ollama answers one question at a time here. A second one would wait in its queue, and waiting
  would count as silence for MODEL_TIMEOUT_S, so the queue is this client's lock.
- A prompt that is longer than the context window is shortened by Ollama without a word. That would
  make evidence disappear, so such a question is not asked at all.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, cast

from botocore.exceptions import ClientError

from backend.app.pipeline.agents.clients import (
    CUT_OFF,
    Image,
    ModelClient,
    Question,
    Reply,
    converse_content,
    converse_usage,
)
from backend.app.pipeline.agents.structured import request_schema
from backend.app.pipeline.config import (
    LOCAL_CONTEXT,
    LOCAL_KEEP_ALIVE,
    LOCAL_MIN_ANSWER,
    LOCAL_TEMPERATURE,
)
from backend.app.pipeline.usage import Usage

if TYPE_CHECKING:
    from strands.types.content import ContentBlock  # type: ignore[import-not-found,unused-ignore]

TOO_LONG = "model_context_window_exceeded"
IMAGE_TOKENS = 700  # a 768 px frame, rounded up
BYTES_PER_TOKEN = 3  # Devanagari has three bytes a letter and about one token; English has more


def missing_package(package: str) -> RuntimeError:
    return RuntimeError(
        f"MODEL_CLIENT=ollama needs the package {package}, which is not installed. "
        "Add it, or set PIPELINE_MODE=fixture."
    )


def check_models(host: str, names: Iterable[str]) -> None:
    """Stop the worker at the start, with the way out, when Ollama is not running or a model was
    not downloaded."""
    try:
        import ollama  # type: ignore[import-not-found,unused-ignore]
    except ImportError:
        raise missing_package("strands-agents[ollama]") from None
    try:
        there = {str(m.model) for m in ollama.Client(host, timeout=10).list().models}
    except Exception as exc:
        raise RuntimeError(
            f"Ollama does not answer at OLLAMA_HOST ({type(exc).__name__}). Start Ollama first."
        ) from None
    for name in dict.fromkeys(names):
        if name not in there and f"{name}:latest" not in there:
            raise RuntimeError(f"Ollama does not have the model {name}. Run: ollama pull {name}")


def room_for_answer(question: Question, schema: str) -> int:
    """How many tokens of the context window the question leaves, estimated on the safe side."""
    words = [question.system, schema, *(p for p in question.parts if isinstance(p, str))]
    pictures = sum(isinstance(p, Image) for p in question.parts)
    size = sum(len(w.encode()) for w in words) // BYTES_PER_TOKEN + pictures * IMAGE_TOKENS
    return LOCAL_CONTEXT - size


class OllamaClient:
    def __init__(self, host: str, timeout_s: float) -> None:
        try:
            import strands.models.ollama  # type: ignore[import-not-found,unused-ignore]  # noqa: F401
        except ImportError:
            raise missing_package("strands-agents[ollama]") from None
        self._host, self._timeout_s = host, timeout_s
        self._one_at_a_time = threading.Lock()

    def ask(self, question: Question) -> Reply:
        shape = request_schema(question.schema)
        room = room_for_answer(question, json.dumps(shape, ensure_ascii=False))
        if room < LOCAL_MIN_ANSWER:
            return Reply("", TOO_LONG, Usage())
        with self._one_at_a_time:
            return self._ask(question, shape, min(question.max_tokens, room))

    def _ask(self, question: Question, shape: dict[str, Any], max_tokens: int) -> Reply:
        import httpx
        import ollama  # type: ignore[import-not-found,unused-ignore]
        from strands import Agent  # type: ignore[import-not-found,unused-ignore]
        from strands.models.ollama import (  # type: ignore[import-not-found,unused-ignore]
            OllamaModel,
        )
        from strands.types.exceptions import (  # type: ignore[import-not-found,unused-ignore]
            ContextWindowOverflowException,
            EventLoopException,
            MaxTokensReachedException,
        )

        agent = Agent(
            model=OllamaModel(
                self._host,
                ollama_client_args={"timeout": self._timeout_s},
                model_id=question.model_id,
                max_tokens=max_tokens,
                temperature=LOCAL_TEMPERATURE,
                keep_alive=LOCAL_KEEP_ALIVE,
                options={"num_ctx": LOCAL_CONTEXT},
                additional_args={"format": shape},
            ),
            system_prompt=question.system,
            callback_handler=None,
            retry_strategy=None,
            load_tools_from_directory=False,
        )
        try:
            blocks = cast("list[ContentBlock]", converse_content(question.parts))
            result = agent(blocks, limits={"turns": 1})
        except Exception as raised:
            exc = raised.__cause__ if isinstance(raised, EventLoopException) else raised
            if isinstance(exc, MaxTokensReachedException):
                return Reply("", "max_tokens", _used(agent))
            if isinstance(exc, ContextWindowOverflowException):
                return Reply("", TOO_LONG, _used(agent))
            if isinstance(exc, ollama.ResponseError):
                error = {"Error": {"Code": "ModelErrorException", "Message": "Ollama failed"}}
                raise ClientError(error, "Chat") from raised  # type: ignore[arg-type]
            if isinstance(exc, (httpx.HTTPError, ConnectionError)):
                raise TimeoutError(f"Ollama did not answer ({type(exc).__name__})") from raised
            raise
        stop = str(result.stop_reason)
        text = "".join(str(block.get("text", "")) for block in result.message["content"])
        return Reply("" if stop in CUT_OFF else text, stop, _used(agent))


def _used(agent: Any) -> Usage:
    return converse_usage(agent.event_loop_metrics.accumulated_usage)


class LocalClients:
    """Every role is answered by Ollama."""

    def __init__(self, client: ModelClient) -> None:
        self._client = client

    def for_role(self, role: str) -> ModelClient:
        return self._client
