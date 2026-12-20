"""One question to one Claude model on Amazon Bedrock, over any of the three clients that
``MODEL_CLIENT`` can name (docs/MODEL_STRATEGY.md §2).

- ``converse``: boto3's ConverseStream with native structured output. Needs no extra package, and is
  the one that reaches every model here (Claude Fable 5.2 is on ``bedrock-runtime`` only).
- ``mantle``: the Messages API through the Anthropic SDK (package ``anthropic[bedrock]``).
- ``strands``: a Strands ``Agent`` without tools (package ``strands-agents``), held to one model
  call so that the job's call budget stays true.

What holds for all three: the effort is always set, ``temperature`` and its kin are never sent, the
stop reason is looked at before the content, and the system prompt is marked for the prompt cache.
Answers are streamed, so MODEL_TIMEOUT_S limits the silence between two pieces and a long answer is
not lost, and paid for again, because it took longer than one timeout.

Failures come out in one vocabulary: ``ModelRefused``, ``AnswerCutOff``, pydantic's
``ValidationError``, and for everything else what the worker's retry policy knows (botocore's
``ClientError`` with its usual codes, or ``TimeoutError``).
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, TypeVar, cast

import urllib3.exceptions
from botocore.exceptions import ClientError
from pydantic import BaseModel

from backend.app.pipeline.agents.ports import AnswerCutOff, ModelRefused
from backend.app.pipeline.agents.structured import first_object, read_answer, request_schema
from backend.app.pipeline.usage import Usage, UsageMeter

if TYPE_CHECKING:
    from strands.types.content import ContentBlock  # type: ignore[import-not-found,unused-ignore]

M = TypeVar("M", bound=BaseModel)


@dataclass(frozen=True)
class Image:
    jpeg: bytes


@dataclass(frozen=True)
class Question:
    """``parts`` is the user message in order. ``plain``: for a model that is not Claude (the second
    judge): no effort, no cache mark, and the schema is part of the text."""

    model_id: str
    system: str
    parts: Sequence[str | Image]
    schema: type[BaseModel]
    effort: str
    max_tokens: int
    plain: bool = False


@dataclass(frozen=True)
class Reply:
    """``stop`` is the API's own word for why the model stopped."""

    text: str
    stop: str
    usage: Usage


class ModelClient(Protocol):
    def ask(self, question: Question) -> Reply: ...


REFUSED = {"refusal", "content_filtered", "guardrail_intervened"}
CUT_OFF = {"max_tokens", "model_context_window_exceeded"}


def answer[M: BaseModel](
    client: ModelClient, question: Question, schema: type[M], *, role: str, meter: UsageMeter
) -> M:
    """The answer to ``question`` as ``schema``. What it used is counted even when it is of no
    use."""
    reply = client.ask(question)
    meter.add(role, reply.usage)
    if reply.stop in REFUSED:
        raise ModelRefused
    if reply.stop in CUT_OFF:
        raise AnswerCutOff
    return read_answer(schema, first_object(reply.text) if question.plain else reply.text)


# --- converse ------------------------------------------------------------------------------------


def converse_usage(counts: Mapping[str, Any]) -> Usage:
    return Usage(
        tokens_in=int(counts.get("inputTokens") or 0),
        tokens_out=int(counts.get("outputTokens") or 0),
        cache_read=int(counts.get("cacheReadInputTokens") or 0),
        cache_write=int(counts.get("cacheWriteInputTokens") or 0),
        calls=1,
    )


def converse_content(parts: Sequence[str | Image]) -> list[dict[str, Any]]:
    return [
        {"text": p} if isinstance(p, str) else {"image": {"format": "jpeg", "source": _raw(p)}}
        for p in parts
    ]


def _raw(image: Image) -> dict[str, bytes]:
    return {"bytes": image.jpeg}


def _lost(exc: Exception) -> TimeoutError:
    return TimeoutError(f"the answer stopped arriving ({type(exc).__name__})")


def _ended_early() -> TimeoutError:
    """The connection closed before the model said why it stopped."""
    return TimeoutError("the answer ended early")


class ConverseClient:
    def __init__(self, bedrock_runtime: Any) -> None:
        self._client = bedrock_runtime

    @staticmethod
    def request(q: Question) -> dict[str, Any]:
        schema = json.dumps(request_schema(q.schema), ensure_ascii=False)
        system: list[dict[str, Any]] = [{"text": q.system}]
        parts = list(q.parts)
        extra: dict[str, Any] = {}
        if q.plain:
            parts.append(
                f"Answer with one JSON object that fits this schema, and no text:\n{schema}"
            )
        else:
            system.append({"cachePoint": {"type": "default"}})
            extra["outputConfig"] = {
                "effort": q.effort,
                "textFormat": {
                    "type": "json_schema",
                    "structure": {"jsonSchema": {"name": q.schema.__name__, "schema": schema}},
                },
            }
        return {
            "modelId": q.model_id,
            "system": system,
            "messages": [{"role": "user", "content": converse_content(parts)}],
            "inferenceConfig": {"maxTokens": q.max_tokens},
            **extra,
        }

    def ask(self, question: Question) -> Reply:
        response = self._client.converse_stream(**self.request(question))
        text: list[str] = []
        stop, usage = "", Usage(calls=1)
        try:
            for event in response["stream"]:
                if "contentBlockDelta" in event:
                    text.append(event["contentBlockDelta"]["delta"].get("text", ""))
                elif "messageStop" in event:
                    stop = str(event["messageStop"]["stopReason"])
                elif "metadata" in event:
                    usage = converse_usage(event["metadata"].get("usage", {}))
        except ClientError as exc:  # an error inside the stream is named "throttlingException"
            code = str(exc.response.get("Error", {}).get("Code", ""))
            error = {
                "Error": {**exc.response.get("Error", {}), "Code": code[:1].upper() + code[1:]}
            }
            raise ClientError(error, exc.operation_name) from exc  # type: ignore[arg-type]
        except urllib3.exceptions.HTTPError as exc:
            raise _lost(exc) from exc
        if not stop:
            raise _ended_early()
        return Reply("".join(text), stop, usage)


# --- mantle --------------------------------------------------------------------------------------


def _missing(package: str, client: str) -> RuntimeError:
    return RuntimeError(
        f"MODEL_CLIENT={client} needs the package {package}, which is not installed. "
        "Add it, or set MODEL_CLIENT=converse."
    )


class MantleClient:
    """``client`` is an ``anthropic.AnthropicBedrockMantle``."""

    def __init__(self, client: Any) -> None:
        self._client = client

    @classmethod
    def create(cls, region: str, profile: str | None, timeout_s: float) -> MantleClient:
        try:
            from anthropic import (  # type: ignore[import-not-found,unused-ignore]
                AnthropicBedrockMantle,
            )
        except ImportError:
            raise _missing("anthropic[bedrock]", "mantle") from None
        return cls(
            AnthropicBedrockMantle(
                aws_region=region, aws_profile=profile, timeout=timeout_s, max_retries=2
            )
        )

    @staticmethod
    def request(q: Question) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        for p in q.parts:
            if isinstance(p, str):
                content.append({"type": "text", "text": p})
            else:
                data = base64.b64encode(p.jpeg).decode()
                source = {"type": "base64", "media_type": "image/jpeg", "data": data}
                content.append({"type": "image", "source": source})
        return {
            "model": q.model_id,
            "max_tokens": q.max_tokens,
            "system": [{"type": "text", "text": q.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": content}],
            "output_config": {
                "effort": q.effort,
                "format": {"type": "json_schema", "schema": request_schema(q.schema)},
            },
        }

    def ask(self, question: Question) -> Reply:
        import anthropic  # type: ignore[import-not-found,unused-ignore]

        try:
            with self._client.messages.stream(**self.request(question)) as stream:
                message = stream.get_final_message()
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as exc:
            raise _lost(exc) from exc
        except anthropic.APIStatusError as exc:
            raise _as_client_error(exc.status_code) from exc
        if message.stop_reason is None:
            raise _ended_early()
        used = message.usage
        return Reply(
            "".join(b.text for b in message.content if b.type == "text"),
            str(message.stop_reason),
            Usage(
                tokens_in=used.input_tokens,
                tokens_out=used.output_tokens,
                cache_read=used.cache_read_input_tokens or 0,
                cache_write=used.cache_creation_input_tokens or 0,
                calls=1,
            ),
        )


def _as_client_error(status: int) -> ClientError:
    """An HTTP status in the words of botocore, which the worker's retry policy reads."""
    code = {
        401: "AccessDeniedException",
        403: "AccessDeniedException",
        429: "ThrottlingException",
        503: "ServiceUnavailableException",
        529: "ServiceUnavailableException",
    }.get(status, "InternalServerException" if status >= 500 else "ValidationException")
    return ClientError({"Error": {"Code": code, "Message": f"HTTP {status}"}}, "Messages")


# --- strands -------------------------------------------------------------------------------------


class StrandsClient:
    """``make_model(model_id, effort, max_tokens)`` returns a ``strands.models.BedrockModel``."""

    def __init__(self, make_model: Any) -> None:
        self._make_model = make_model

    @classmethod
    def create(cls, region: str, profile: str | None, timeout_s: float) -> StrandsClient:
        try:
            import boto3
            from botocore.config import Config
            from strands.models import (  # type: ignore[import-not-found,unused-ignore]
                BedrockModel,
            )
        except ImportError:
            raise _missing("strands-agents", "strands") from None
        session = boto3.session.Session(region_name=region, profile_name=profile)
        config = Config(
            connect_timeout=5,
            read_timeout=timeout_s,
            retries={"mode": "adaptive", "max_attempts": 3},
        )

        def make_model(model_id: str, effort: str, max_tokens: int) -> Any:
            return BedrockModel(
                boto_session=session,
                boto_client_config=config,
                model_id=model_id,
                max_tokens=max_tokens,
                additional_request_fields={"output_config": {"effort": effort}},
            )

        return cls(make_model)

    def ask(self, question: Question) -> Reply:
        from strands import Agent  # type: ignore[import-not-found,unused-ignore]
        from strands.types.exceptions import (  # type: ignore[import-not-found,unused-ignore]
            ContextWindowOverflowException,
            EventLoopException,
            MaxTokensReachedException,
            ModelThrottledException,
        )

        agent = Agent(
            model=self._make_model(question.model_id, question.effort, question.max_tokens),
            system_prompt=[{"text": question.system}, {"cachePoint": {"type": "default"}}],
            callback_handler=None,
            retry_strategy=None,
            load_tools_from_directory=False,
        )
        stop = ""
        output: Any = None
        try:
            result = agent(
                cast("list[ContentBlock]", converse_content(question.parts)),
                structured_output_model=question.schema,
                limits={"turns": 1},
            )
            stop, output = str(result.stop_reason), result.structured_output
        except Exception as raised:
            exc = raised.__cause__ if isinstance(raised, EventLoopException) else raised
            if isinstance(exc, MaxTokensReachedException):
                stop = "max_tokens"
            elif isinstance(exc, ContextWindowOverflowException):
                stop = "model_context_window_exceeded"
            elif isinstance(exc, ModelThrottledException):
                error = {"Error": {"Code": "ThrottlingException", "Message": "throttled"}}
                raise ClientError(error, "ConverseStream") from raised  # type: ignore[arg-type]
            elif isinstance(exc, urllib3.exceptions.HTTPError):
                raise _lost(exc) from raised
            elif isinstance(exc, ClientError):
                raise exc from raised
            else:
                raise
        usage = converse_usage(agent.event_loop_metrics.accumulated_usage)
        if output is not None:
            return Reply(output.model_dump_json(by_alias=True), "end_turn", usage)
        if not usage.tokens_out and stop not in REFUSED | CUT_OFF:
            raise _ended_early()  # the counts are the last thing Bedrock sends
        return Reply(_last_words(agent.messages), stop, usage)


def _last_words(messages: Sequence[Mapping[str, Any]]) -> str:
    """What the model answered when Strands could not use it: the input it gave the output tool, or
    its text. Reading it again then says what is wrong with it."""
    for message in reversed(messages):
        if message["role"] == "assistant":
            for block in message["content"]:
                if "toolUse" in block:
                    return json.dumps(block["toolUse"]["input"], ensure_ascii=False)
            return "".join(str(block.get("text", "")) for block in message["content"])
    return ""
