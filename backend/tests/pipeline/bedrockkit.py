"""A pretend Amazon Bedrock (and Transcribe, when a test answers for it) on localhost, so that the
adapters are tested with the real client libraries: boto3 checks and signs the request and decodes
the event stream, as it will on AWS.

A test hands it answers in order. Each is an ``Answer`` (a model's reply, for Converse and the
Messages API alike), or a dict (the JSON of ``invoke_model``), or an ``HttpError``.
"""

from __future__ import annotations

import json
import struct
import threading
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote

import pytest


@dataclass(frozen=True)
class Answer:
    text: str = ""
    stop: str = "end_turn"
    tool: dict[str, Any] | None = None  # the input of a call to the one tool that was offered
    usage: tuple[int, int, int, int] = (100, 20, 0, 0)  # in, out, cache read, cache write
    breaks: str = ""  # "hang", "cut" or an exception's name, after the first piece of text


@dataclass(frozen=True)
class HttpError:
    status: int
    code: str


@dataclass
class Asked:
    path: str
    body: dict[str, Any]
    headers: dict[str, str]


@dataclass
class Bedrock:
    answers: list[Any] = field(default_factory=list)
    asked: list[Asked] = field(default_factory=list)
    hang_s: float = 3.0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self, asked: Asked) -> Any:
        with self.lock:
            self.asked.append(asked)
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return answer(asked) if callable(answer) else answer


def _message(payload: dict[str, Any], **headers: str) -> bytes:
    """One message of AWS's event-stream encoding."""
    data = json.dumps(payload).encode()
    head = b""
    headers = {"message_type": "event", "content_type": "application/json", **headers}
    for name, value in headers.items():
        key = ":" + name.replace("_", "-")
        head += struct.pack("!B", len(key)) + key.encode() + b"\x07"
        head += struct.pack("!H", len(value)) + value.encode()
    prelude = struct.pack("!II", len(head) + len(data) + 16, len(head))
    body = prelude + struct.pack("!I", zlib.crc32(prelude)) + head + data
    return body + struct.pack("!I", zlib.crc32(body))


def _converse(answer: Answer, tool: str) -> Iterator[bytes]:
    def event(kind: str, payload: dict[str, Any]) -> bytes:
        return _message(payload, event_type=kind)

    yield event("messageStart", {"role": "assistant"})
    signed = {"reasoningContent": {"signature": "c2ln"}}  # thinking comes back without its text
    yield event("contentBlockDelta", {"contentBlockIndex": 0, "delta": signed})
    yield event("contentBlockStop", {"contentBlockIndex": 0})
    if answer.tool is not None:
        start = {"toolUse": {"toolUseId": "t1", "name": tool}}
        yield event("contentBlockStart", {"contentBlockIndex": 1, "start": start})
        part = {"toolUse": {"input": json.dumps(answer.tool)}}
        yield event("contentBlockDelta", {"contentBlockIndex": 1, "delta": part})
        yield event("contentBlockStop", {"contentBlockIndex": 1})
    half = len(answer.text) // 2
    for piece in (answer.text[:half], answer.text[half:]):
        if piece:
            yield event("contentBlockDelta", {"contentBlockIndex": 2, "delta": {"text": piece}})
        if answer.breaks in ("hang", "cut"):
            yield answer.breaks.encode()
            return
        if answer.breaks:
            yield _message(
                {"message": "no"}, message_type="exception", exception_type=answer.breaks
            )
            return
    if answer.text:
        yield event("contentBlockStop", {"contentBlockIndex": 2})
    yield event("messageStop", {"stopReason": answer.stop})
    names = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens")
    usage = dict(zip(names, answer.usage, strict=True))
    usage["totalTokens"] = sum(answer.usage)
    yield event("metadata", {"usage": usage, "metrics": {"latencyMs": 5}})


def _messages(answer: Answer) -> Iterator[bytes]:
    """The server-sent events of the Messages API."""

    def event(kind: str, **payload: Any) -> bytes:
        return f"event: {kind}\ndata: {json.dumps({'type': kind, **payload})}\n\n".encode()

    tokens_in, tokens_out, read, write = answer.usage
    usage = {
        "input_tokens": tokens_in,
        "output_tokens": 1,
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
    }
    message = {
        **{"id": "msg_1", "type": "message", "role": "assistant", "model": "m", "content": []},
        **{"stop_reason": None, "stop_sequence": None, "usage": usage},
    }
    yield event("message_start", message=message)
    yield event("content_block_start", index=0, content_block={"type": "text", "text": ""})
    yield event("content_block_delta", index=0, delta={"type": "text_delta", "text": answer.text})
    if answer.breaks in ("hang", "cut"):
        yield answer.breaks.encode()
        return
    yield event("content_block_stop", index=0)
    stopped = {"stop_reason": answer.stop, "stop_sequence": None}
    yield event("message_delta", delta=stopped, usage={"output_tokens": tokens_out})
    yield event("message_stop")


def _handler(bedrock: Bedrock) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None: ...

        def _head(self, status: int, kind: str, **headers: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            for name, value in headers.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked = Asked(unquote(self.path), body, dict(self.headers))
            answer = bedrock.take(asked)
            if isinstance(answer, HttpError):
                error = {"message": "no", "error": {"type": "x", "message": "no"}}
                self._head(answer.status, "application/json", x_amzn_ErrorType=answer.code)
                self.wfile.write(json.dumps(error).encode())
                return
            if isinstance(answer, dict):
                self._head(200, "application/json")
                self.wfile.write(json.dumps(answer).encode())
                return
            if "/messages" in asked.path:
                self._head(200, "text/event-stream")
                pieces = _messages(answer)
            else:
                self._head(200, "application/vnd.amazon.eventstream")
                tools = body.get("toolConfig", {}).get("tools", [])
                names = [t["toolSpec"]["name"] for t in tools if "toolSpec" in t]
                pieces = _converse(answer, names[0] if names else "")
            for piece in pieces:
                if piece == b"hang":
                    time.sleep(bedrock.hang_s)
                elif piece != b"cut":
                    self.wfile.write(piece)
                    self.wfile.flush()

    return Handler


@contextmanager
def serve(monkeypatch: pytest.MonkeyPatch) -> Iterator[Bedrock]:
    bedrock = Bedrock()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(bedrock))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    for name, value in {
        "AWS_ENDPOINT_URL": url,  # for every service: nothing in these tests may leave this PC
        "ANTHROPIC_BEDROCK_MANTLE_BASE_URL": url,
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_EC2_METADATA_DISABLED": "true",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    try:
        yield bedrock
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
