"""The local adapters of MODEL_CLIENT=ollama: Whisper, and Ollama through Strands Agents.

A pretend Ollama answers on localhost, so the real client libraries are tested where they are
installed. Whisper is replaced by the words it would return: its model is too large for a test."""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from backend.app.contracts.enums import JobStatus
from backend.app.core.settings import Settings
from backend.app.pipeline import keys, services
from backend.app.pipeline.agents.clients import Image, Question
from backend.app.pipeline.agents.ollama import TOO_LONG, OllamaClient, check_models, room_for_answer
from backend.app.pipeline.alignment.weights import Weights, load_weights
from backend.app.pipeline.config import LOCAL_CONTEXT, LOCAL_MIN_ANSWER
from backend.app.pipeline.context import StageError
from backend.app.pipeline.embeddings.local import OllamaEmbedder
from backend.app.pipeline.fakes import FakeEmbedder, MemoryStore
from backend.app.pipeline.schemas.verdicts import ClaimVerdicts
from backend.app.pipeline.services import answered_by, embedding_space, is_local, local_models
from backend.app.pipeline.speech.parse import build_transcript
from backend.app.pipeline.speech.transcribe import transcribe_job_audio, wait_for_completion
from backend.app.pipeline.speech.whisper import WhisperTranscriber, as_transcribe_result, whisper
from backend.app.workers.retry import classify
from backend.tests.pipeline.awskit import PretendAws, aws_settings, fixture
from backend.tests.pipeline.test_stages import JOB, comparable, drive, replays, uploaded
from backend.tests.pipeline.test_stages import worker as worker  # the fixture

with_ollama = pytest.mark.skipif(
    importlib.util.find_spec("strands") is None or importlib.util.find_spec("ollama") is None,
    reason="strands-agents[ollama] is not installed",
)
MODELS = ["test-speech", "test-vision", "test-agent", "test-verifier", "test-embedding"]
VERDICTS = {
    "verdicts": [
        {
            "claimRef": "i-01.name",
            "verdict": "supported",
            "citedEvidenceIds": ["e-0001"],
            "rationale": "गाजर दिखी",
        }
    ]
}


def local_settings(**changes: Any) -> Settings:
    """``model_copy`` does not validate, so this works before and after the settings know ollama."""
    return aws_settings().model_copy(update={"model_client": "ollama", **changes})


# --- a pretend Ollama -----------------------------------------------------------------------------


@dataclass
class Ollama:
    host: str = ""
    answer: Callable[[dict[str, Any]], Any] = lambda _body: VERDICTS
    done: str = "stop"
    status: int = 200
    silent_s: float = 0.0
    models: list[str] = field(default_factory=lambda: list(MODELS))
    asked: list[dict[str, Any]] = field(default_factory=list)
    at_once: int = 0
    most_at_once: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


def _handler(ollama: Ollama) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None: ...

        def _json(self, status: int, *lines: Any) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            for line in lines:
                self.wfile.write(json.dumps(line).encode() + b"\n")

        def do_GET(self) -> None:
            self._json(200, {"models": [{"model": m} for m in ollama.models]})

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with ollama.lock:
                ollama.asked.append({"path": self.path, **body})
                ollama.at_once += 1
                ollama.most_at_once = max(ollama.most_at_once, ollama.at_once)
            time.sleep(ollama.silent_s)
            with ollama.lock:
                ollama.at_once -= 1
            if ollama.status != 200:
                self._json(ollama.status, {"error": "a secret detail"})
            elif self.path == "/api/embed":
                self._json(200, {"embeddings": FakeEmbedder().embed_texts(body["input"])})
            else:
                text = json.dumps(ollama.answer(body), ensure_ascii=False)
                half = len(text) // 2
                said = [
                    {"message": {"role": "assistant", "content": t}, "done": False}
                    for t in (text[:half], text[half:])
                ]
                self._json(
                    200,
                    *said,
                    {
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "done_reason": ollama.done,
                        "prompt_eval_count": 100,
                        "eval_count": 20,
                        "total_duration": 1,
                    },
                )

    return Handler


@pytest.fixture
def ollama() -> Iterator[Ollama]:
    pretend = Ollama()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(pretend))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pretend.host = f"http://127.0.0.1:{server.server_port}"
    try:
        yield pretend
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def question(**changes: Any) -> Question:
    parts = ["the evidence", "Frame f-018500 at 18.500s", Image(b"\xff\xd8jpeg")]
    given = {
        "model_id": "test-verifier",
        "system": "the rules",
        "parts": parts,
        "schema": ClaimVerdicts,
        "effort": "low",
        "max_tokens": 700,
        "plain": False,
    }
    return Question(**{**given, **changes})


# --- Ollama through Strands -----------------------------------------------------------------------


@with_ollama
def test_a_question_reaches_ollama_whole_and_its_answer_comes_back(ollama: Ollama) -> None:
    reply = OllamaClient(ollama.host, 5).ask(question())
    assert json.loads(reply.text) == VERDICTS
    assert (reply.usage.tokens_in, reply.usage.tokens_out) == (100, 20)
    [asked] = ollama.asked
    assert asked["model"] == "test-verifier"
    assert asked["options"]["num_ctx"] == LOCAL_CONTEXT
    assert asked["options"]["num_predict"] == 700
    assert asked["format"]["properties"].keys() == {"verdicts"}  # the shape is forced by Ollama
    assert not asked.get("tools")  # the small vision models cannot call tools
    said = [
        (m["role"], m.get("content") or "", len(m.get("images") or [])) for m in asked["messages"]
    ]
    assert said == [
        ("system", "the rules", 0),
        ("user", "the evidence", 0),
        ("user", "Frame f-018500 at 18.500s", 0),
        ("user", "", 1),
    ]


@with_ollama
def test_an_answer_that_was_cut_off_is_not_used(ollama: Ollama) -> None:
    ollama.done = "length"
    reply = OllamaClient(ollama.host, 5).ask(question())
    assert (reply.text, reply.stop) == ("", "max_tokens")


@with_ollama
def test_errors_are_retried_and_their_text_is_not_kept(ollama: Ollama) -> None:
    ollama.status = 500
    with pytest.raises(Exception) as failed:
        OllamaClient(ollama.host, 5).ask(question())
    assert classify(failed.value).retryable
    assert "secret" not in str(failed.value)


@with_ollama
def test_silence_is_a_timeout_and_so_is_no_ollama(ollama: Ollama) -> None:
    ollama.silent_s = 1.5
    with pytest.raises(TimeoutError):
        OllamaClient(ollama.host, 0.3).ask(question())
    with pytest.raises(TimeoutError):
        OllamaClient("http://127.0.0.1:9", 1).ask(question())


@with_ollama
def test_one_question_at_a_time(ollama: Ollama) -> None:
    ollama.silent_s = 0.1
    client = OllamaClient(ollama.host, 5)
    threads = [threading.Thread(target=client.ask, args=(question(),)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ollama.asked) == 3
    assert ollama.most_at_once == 1


@with_ollama
def test_a_question_that_would_be_shortened_is_not_asked(ollama: Ollama) -> None:
    reply = OllamaClient(ollama.host, 5).ask(question(parts=["गाजर " * LOCAL_CONTEXT]))
    assert (reply.text, reply.stop) == ("", TOO_LONG)
    assert ollama.asked == []


def test_pictures_count_towards_the_length() -> None:
    few, many = (question(parts=[Image(b"x")] * n) for n in (8, 40))
    assert room_for_answer(few, "{}") > LOCAL_MIN_ANSWER
    assert room_for_answer(many, "{}") < 0


@with_ollama
def test_the_answer_may_only_use_the_room_that_is_left(ollama: Ollama) -> None:
    OllamaClient(ollama.host, 5).ask(question(parts=["a" * 20_000], max_tokens=16_000))
    allowed = ollama.asked[0]["options"]["num_predict"]
    assert LOCAL_MIN_ANSWER < allowed < LOCAL_CONTEXT - 6000


@with_ollama
def test_the_worker_says_at_the_start_what_to_do(ollama: Ollama) -> None:
    ollama.models = ["a:3b", "b:latest"]
    check_models(ollama.host, ["a:3b", "b", "b:latest"])
    with pytest.raises(RuntimeError, match="ollama pull c:7b"):
        check_models(ollama.host, ["a:3b", "c:7b"])
    with pytest.raises(RuntimeError, match="Start Ollama"):
        check_models("http://127.0.0.1:9", ["a:3b"])


def test_a_missing_package_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "ollama", None)
    monkeypatch.setitem(sys.modules, "strands.models.ollama", None)
    for start in (lambda: check_models("http://x", []), lambda: OllamaClient("http://x", 1)):
        with pytest.raises(RuntimeError, match=r"strands-agents\[ollama\].*PIPELINE_MODE=fixture"):
            start()
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    with pytest.raises(RuntimeError, match="faster-whisper"):
        whisper("small")


# --- embeddings -----------------------------------------------------------------------------------


def test_the_embedder_names_the_task_where_the_model_needs_it() -> None:
    asked: list[Any] = []

    def embed(**given: Any) -> Any:
        asked.append(given)
        return SimpleNamespace(embeddings=[[1, 2]] * len(given["input"]))

    client = SimpleNamespace(embed=embed)
    assert OllamaEmbedder(client, "nomic-embed-text").embed_texts(["a", "b"]) == [[1.0, 2.0]] * 2
    OllamaEmbedder(client, "bge-m3").embed_texts(["a"])
    assert [a["input"] for a in asked] == [["clustering: a", "clustering: b"], ["a"]]
    assert OllamaEmbedder(client, "bge-m3").embed_texts([]) == []
    assert len(asked) == 2


def test_weights_without_pictures_still_sum_to_one() -> None:
    w = load_weights()
    text = w.without_pictures()
    assert text.w_x == 0.0
    assert np.isclose(text.w_t + text.w_s + text.w_l, 1.0)
    assert np.isclose(text.w_t / text.w_s, w.w_t / w.w_s)
    with pytest.raises(ValueError, match="pictures only"):
        Weights(version=1, w_t=0, w_s=0, w_x=1, w_l=0).without_pictures()


# --- Whisper --------------------------------------------------------------------------------------


def word(text: str, start: float, end: float, probability: float = 0.9) -> Any:
    return SimpleNamespace(word=text, start=start, end=end, probability=probability)


HEARD = [
    word(" दो", 0.5, 0.8),
    word(" चम्मच", 0.8, 1.2),
    word(" घी।", 1.2, 1.6, 0.45),
    word(" 1.5", 1.7, 2.0),
    word(" कप,", 2.0, 2.2),
    word(" (दूध)!", 2.2, 2.6),
    word(" ...", 2.6, 2.7),
    word(" ", 2.7, 2.8),
]


def test_whispers_words_become_utterances() -> None:
    transcript = build_transcript(
        as_transcribe_result(HEARD), job_id=JOB, source="amazon-transcribe"
    )
    first, second = transcript["utterances"]
    assert first["textOriginal"] == "दो चम्मच घी।"
    assert second["textOriginal"] == "1.5 कप, दूध!"
    assert (first["startS"], first["endS"]) == (0.5, 1.6)


def test_odd_numbers_from_whisper_are_made_valid() -> None:
    raw = as_transcribe_result([word("घी", -0.1, -0.2, 1.0000001)])
    assert raw["results"]["items"][0]["start_time"] == "0.000"
    assert raw["results"]["items"][0]["alternatives"][0]["confidence"] == "1.000"
    assert build_transcript(raw, job_id=JOB, source="amazon-transcribe")["utterances"]


def audio_store() -> MemoryStore:
    store = MemoryStore()
    store.put_bytes(keys.audio_key(JOB), b"flac", "audio/flac")
    return store


def stage(store: MemoryStore, transcriber: WhisperTranscriber) -> Any:
    return transcribe_job_audio(
        JOB,
        transcriber=transcriber,
        store=store,
        language_hint="hi-en",
        consent_given=True,
        has_audio=True,
        sleep=lambda _s: time.sleep(0.01),
    )


def test_the_transcribe_stage_runs_on_whisper() -> None:
    heard: list[bytes] = []
    paths: list[Path] = []

    def hear(audio: Path) -> list[Any]:
        heard.append(audio.read_bytes())
        paths.append(audio)
        return HEARD

    store = audio_store()
    stage(store, WhisperTranscriber(store, hear))
    assert heard == [b"flac"]
    assert not paths[0].exists()  # the sound is deleted again
    assert len(store.get_json(keys.transcript_key(JOB))["utterances"]) == 2


def test_a_failure_is_reported_by_type_and_can_be_retried() -> None:
    answers: list[Any] = [RuntimeError("what was said"), HEARD]

    def hear(_audio: Path) -> list[Any]:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    store = audio_store()
    transcriber = WhisperTranscriber(store, hear)
    with pytest.raises(StageError) as failed:
        stage(store, transcriber)
    assert failed.value.retryable
    assert "RuntimeError" in str(failed.value.log_detail)
    assert "what was said" not in str(failed.value.log_detail)
    stage(store, transcriber)
    assert store.exists(keys.transcript_key(JOB))


def test_a_second_start_joins_the_first() -> None:
    go, calls = threading.Event(), []

    def hear(_audio: Path) -> list[Any]:
        calls.append(1)
        go.wait(5)
        return HEARD

    transcriber = WhisperTranscriber(audio_store(), hear)
    name = transcriber.start(JOB, keys.audio_key(JOB), "hi")
    assert transcriber.poll(name) == "IN_PROGRESS"
    assert transcriber.start(JOB, keys.audio_key(JOB), "hi") == name
    go.set()
    wait_for_completion(transcriber, name, timeout_s=5, sleep=lambda _s: time.sleep(0.01))
    assert transcriber.fetch(name)["results"]["items"]
    assert calls == [1]
    with pytest.raises(ValueError, match="language_hint"):
        transcriber.start(JOB, keys.audio_key(JOB), "en")


# --- the whole pipeline ---------------------------------------------------------------------------


def as_bedrock(message: dict[str, Any]) -> dict[str, Any]:
    return {"image": {}} if message.get("images") else {"text": message["content"]}


@with_ollama
def test_local_models_make_the_recipe(
    worker: Any, ollama: Ollama, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    recorded = fixture("transcribe_raw.json")["results"]["items"]
    words: list[Any] = []
    for item in recorded:
        content = item["alternatives"][0]["content"]
        if item["type"] == "punctuation":
            words[-1].word += content
        else:
            sure = float(item["alternatives"][0]["confidence"])
            words.append(word(content, float(item["start_time"]), float(item["end_time"]), sure))
    monkeypatch.setattr(services, "whisper", lambda _model: lambda _audio: words)
    monkeypatch.setattr(services, "ollama_host", lambda _settings: ollama.host)
    store = uploaded()
    recordings = PretendAws(store)

    def answer(body: dict[str, Any]) -> Any:
        said = [as_bedrock(m) for m in body["messages"] if m["role"] == "user"]
        return recordings.model(body["model"], said).model_dump(mode="json", by_alias=True)

    ollama.answer = answer
    settings = local_settings()
    with caplog.at_level(logging.INFO):
        run = drive(worker, settings=settings, store=store)
    assert run.job.status is JobStatus.NEEDS_REVIEW, run.job.error
    expected = drive(worker, settings=aws_settings(), models=replays)
    assert [i["name"] for i in comparable(run.recipe)["ingredients"]] == [
        i["name"] for i in comparable(expected.recipe)["ingredients"]
    ]
    assert {a["model"] for a in ollama.asked} == set(MODELS)
    assert run.store.get_json(keys.metrics_key(JOB))["stages"]["vision"]["tokens_in"] > 0
    pairs = run.store.get_json(keys.alignment_key(JOB))
    assert pairs["weights"]["wX"] == 0.0
    assert all(p["components"]["crossModal"] == 0.0 for p in pairs["pairs"])


def test_the_mode_is_chosen_by_model_client() -> None:
    assert is_local(local_settings())
    assert not is_local(aws_settings())
    cloud, local = aws_settings(), local_settings()
    assert embedding_space(local, replaying=False) != embedding_space(cloud, replaying=False)
    assert embedding_space(local, replaying=True) == embedding_space(cloud, replaying=True)
    assert answered_by(local, replaying=False)


@with_ollama
def test_a_model_that_was_not_pulled_stops_the_worker(
    ollama: Ollama, monkeypatch: pytest.MonkeyPatch
) -> None:
    ollama.models = ["test-vision"]
    monkeypatch.setattr(services, "ollama_host", lambda _settings: ollama.host)
    with pytest.raises(RuntimeError, match="ollama pull"):
        local_models(local_settings(), uploaded())
