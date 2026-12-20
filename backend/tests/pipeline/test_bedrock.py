"""The Bedrock adapters (agents/clients.py, agents/models.py, vision/bedrock_vision.py,
embeddings/nova.py) against a pretend Bedrock on localhost. The tests of the ``strands`` and
``mantle`` clients run only where those packages are installed; ``converse`` needs neither."""

# ruff: noqa: E402 - without boto3 this file is skipped
from __future__ import annotations

import base64
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("boto3")

from botocore.exceptions import ClientError
from pydantic import ValidationError

from backend.app.core.settings import Settings
from backend.app.pipeline.agents.clients import Question
from backend.app.pipeline.agents.models import BedrockClients, BedrockText, model_ids
from backend.app.pipeline.agents.ports import AnswerCutOff, ModelRefused
from backend.app.pipeline.config import EMBED_DIMENSION
from backend.app.pipeline.embeddings.nova import NovaEmbedder
from backend.app.pipeline.fakes import MemoryStore
from backend.app.pipeline.schemas.speech import SpeechNormalizationOutput
from backend.app.pipeline.schemas.verdicts import ClaimVerdicts
from backend.app.pipeline.schemas.vision import VisionWindowInput, WindowFrame
from backend.app.pipeline.usage import UsageMeter, usage_metrics
from backend.app.pipeline.vision.bedrock_vision import BedrockVision, JobImages
from backend.app.pipeline.vision.ports import VisionRefused
from backend.app.workers.retry import classify
from backend.tests.pipeline.bedrockkit import Answer, Asked, Bedrock, HttpError, serve

PACKAGE = {"strands": "strands", "mantle": "anthropic"}
VERDICTS = {
    "verdicts": [
        {
            "claimRef": "i-01.name",
            "verdict": "supported",
            "citedEvidenceIds": ["e-0001"],
            "rationale": "Shown.",
        }
    ]
}
SEEN = {
    "windowId": "w-01",
    "frameIds": ["f-018500"],
    "observations": [],
    "actions": [],
    "textures": [],
    "colors": ["orange"],
    "visibleLabels": [],
    "notObservable": [],
}


@pytest.fixture
def bedrock(monkeypatch: pytest.MonkeyPatch) -> Iterator[Bedrock]:
    with serve(monkeypatch) as server:
        yield server


def settings(client: str = "converse", **changes: Any) -> Settings:
    prefix = "anthropic." if client == "mantle" else "global.anthropic."
    ids = ("speech", "vision", "agent", "verifier")
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        **{
            "queue_mode": "local",
            "model_client": client,
            "model_timeout_s": 1,
            "embedding_model_id": "amazon.nova-2-multimodal-embeddings-v1:0",
            "escalation_model_id": "global.anthropic.claude-fable-5-2",
            **{f"{i}_model_id": f"{prefix}claude-opus-5-5" for i in ids},
            **changes,
        },
    )


@pytest.fixture(params=["converse", "mantle", "strands"])
def client(request: pytest.FixtureRequest) -> str:
    name = str(request.param)
    if name in PACKAGE and importlib.util.find_spec(PACKAGE[name]) is None:
        pytest.skip(f"{PACKAGE[name]} is not installed")
    return name


def reply(client: str, data: dict[str, Any], **changes: Any) -> Answer:
    """Strands has the model answer through a tool call."""
    if client == "strands":
        return Answer(tool=data, stop="tool_use", **changes)
    return Answer(json.dumps(data), **changes)


def model(client: str, meter: UsageMeter | None = None, **changes: Any) -> BedrockText:
    s = settings(client, **changes)
    return BedrockText(BedrockClients(s), model_ids(s), meter or UsageMeter(), limit=16000)


def verify(text: BedrockText) -> Any:
    return text.structured(
        role="verifier",
        system="You check claims.",
        user="<evidence>घी</evidence>",
        schema=ClaimVerdicts,
        effort="high",
    )


# --- all three clients ----------------------------------------------------------------------------


def test_a_question_gets_its_answer_and_is_counted(bedrock: Bedrock, client: str) -> None:
    bedrock.answers = [reply(client, VERDICTS, usage=(1200, 300, 800, 50))]
    meter = UsageMeter()
    answer = verify(model(client, meter))
    assert answer == ClaimVerdicts.model_validate(VERDICTS)
    assert usage_metrics(meter.read()) == {
        "tokens_in": 1200.0,
        "tokens_out": 300.0,
        "tokens_cache_read": 800.0,
        "tokens_cache_write": 50.0,
    }
    assert meter.read()["verifier"].calls == len(bedrock.asked) == 1


def test_the_effort_is_set_and_no_sampling_parameter_is_sent(bedrock: Bedrock, client: str) -> None:
    bedrock.answers = [reply(client, VERDICTS)]
    verify(model(client))
    [asked] = bedrock.asked
    text = json.dumps(asked.body, ensure_ascii=False)
    assert '"effort": "high"' in text
    assert not any(word in text.casefold() for word in ("temperature", "topp", "top_p", "topk"))
    assert "<evidence>घी</evidence>" in text and "You check claims." in text
    assert '"thinking"' not in text  # always on for this model, and not a setting


def test_a_refusal_is_not_read_as_an_answer(bedrock: Bedrock, client: str) -> None:
    stop = "refusal" if client == "mantle" else "content_filtered"
    bedrock.answers = [Answer(json.dumps(VERDICTS), stop=stop)]
    meter = UsageMeter()
    with pytest.raises(ModelRefused):
        verify(model(client, meter))
    assert meter.read()["verifier"].tokens_in == 100 and len(bedrock.asked) == 1


def test_an_answer_that_was_cut_off_is_said_to_be_so(bedrock: Bedrock, client: str) -> None:
    bedrock.answers = [Answer('{"verdicts": [{"claimRe', stop="max_tokens")]
    meter = UsageMeter()
    with pytest.raises(AnswerCutOff):
        verify(model(client, meter))
    assert meter.read()["verifier"].tokens_out == 20 and len(bedrock.asked) == 1


def test_a_wrong_shape_is_one_call_and_a_validation_error(bedrock: Bedrock, client: str) -> None:
    wrong = {"verdicts": [{**VERDICTS["verdicts"][0], "verdict": "perhaps"}]}
    bedrock.answers = [reply(client, wrong)]
    with pytest.raises(ValidationError) as caught:
        verify(model(client))
    assert caught.value.errors()[0]["loc"] == ("verdicts", 0, "verdict")
    assert len(bedrock.asked) == 1  # the one retry belongs to the stage and its budget


def test_pictures_follow_the_text_each_after_its_caption(bedrock: Bedrock, client: str) -> None:
    bedrock.answers = [reply(client, SEEN)]
    store = MemoryStore()
    keys = [f"jobs/j/frames/f-0{t}.jpg" for t in (18500, 19000)]
    for key in keys:
        store.put_bytes(key, f"picture {key}".encode(), "image/jpeg")
    s = settings(client)
    vision = BedrockVision(
        BedrockClients(s), model_ids(s), JobImages(store), UsageMeter(), effort="high", limit=16000
    )
    window = VisionWindowInput(
        window_id="w-01",
        mode="describe",
        system="You describe.",
        user="<evidence>{}</evidence>",
        frames=[
            WindowFrame(frame_id=f"f-0{t}", t_s=t / 1000, s3_key=key)
            for t, key in zip((18500, 19000), keys, strict=True)
        ],
    )
    assert vision.analyze_window(window).colors == ["orange"]
    [asked] = bedrock.asked
    [message] = asked.body["messages"]
    said = []
    for block in message["content"]:
        source = block.get("source") or block.get("image", {}).get("source")
        data = source and (source.get("data") or source.get("bytes"))
        said.append(base64.b64decode(data).decode() if data else block.get("text"))
    assert said[:5] == [
        "<evidence>{}</evidence>",
        "Frame f-018500 at 18.500s",
        f"picture {keys[0]}",
        "Frame f-019000 at 19.000s",
        f"picture {keys[1]}",
    ]
    assert "4000" in json.dumps(asked.body)  # the output cap of the vision role
    bedrock.answers = [Answer(stop="refusal" if client == "mantle" else "content_filtered")]
    with pytest.raises(VisionRefused):
        vision.analyze_window(window)


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (429, "ThrottlingException", ("model_throttled", True)),
        (403, "AccessDeniedException", ("processing_failed", False)),
        (400, "ValidationException", ("processing_failed", True)),
    ],
)
def test_errors_reach_the_workers_retry_policy(
    bedrock: Bedrock, client: str, status: int, code: str, expected: tuple[str, bool]
) -> None:
    bedrock.answers = [HttpError(status, code)]
    with pytest.raises(Exception) as caught:
        verify(model(client))
    error = classify(caught.value)
    assert (str(error.code), error.retryable) == expected


@pytest.mark.parametrize("breaks", ["hang", "cut"])
def test_an_answer_that_stops_arriving_is_a_timeout(
    bedrock: Bedrock, client: str, breaks: str
) -> None:
    bedrock.answers = [Answer("half an answer", breaks=breaks)]
    with pytest.raises(Exception) as caught:
        verify(model(client))
    assert isinstance(caught.value, TimeoutError), repr(caught.value)
    assert len(bedrock.asked) == 1  # not asked again behind the budget's back


def test_the_next_question_knows_nothing_of_the_last(bedrock: Bedrock, client: str) -> None:
    bedrock.answers = [reply(client, VERDICTS)]
    text = model(client)
    verify(text)
    verify(text)
    first, second = bedrock.asked
    assert first.body["messages"] == second.body["messages"]


# --- converse -------------------------------------------------------------------------------------


def test_the_converse_request(bedrock: Bedrock) -> None:
    bedrock.answers = [Answer(json.dumps(VERDICTS))]
    verify(model("converse"))
    [asked] = bedrock.asked
    assert asked.path == "/model/global.anthropic.claude-opus-5-5/converse-stream"
    body = asked.body
    assert body["system"] == [
        {"text": "You check claims."},
        {"cachePoint": {"type": "default"}},
    ]
    assert body["inferenceConfig"] == {"maxTokens": 8000}
    form = body["outputConfig"]["textFormat"]["structure"]["jsonSchema"]
    assert form["name"] == "ClaimVerdicts"
    assert json.loads(form["schema"])["additionalProperties"] is False


def test_max_output_tokens_is_the_upper_limit(bedrock: Bedrock) -> None:
    bedrock.answers = [Answer('{"items": []}')]
    s = settings()
    text = BedrockText(BedrockClients(s), model_ids(s), UsageMeter(), limit=5000)
    text.structured(
        role="speech", system="s", user="u", schema=SpeechNormalizationOutput, effort="medium"
    )
    assert bedrock.asked[0].body["inferenceConfig"] == {"maxTokens": 5000}


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("throttlingException", "model_throttled"),
        ("serviceUnavailableException", "model_throttled"),
        ("internalServerException", "processing_failed"),
    ],
)
def test_an_error_inside_the_stream_has_its_usual_name(
    bedrock: Bedrock, name: str, code: str
) -> None:
    bedrock.answers = [Answer("half an answer", breaks=name)]
    with pytest.raises(ClientError) as caught:
        verify(model("converse"))
    error = classify(caught.value)
    assert (str(error.code), error.retryable) == (code, True)


def test_other_capitals_in_an_enum_are_accepted(bedrock: Bedrock) -> None:
    loud = {"verdicts": [{**VERDICTS["verdicts"][0], "verdict": "Supported"}]}
    bedrock.answers = [Answer(json.dumps(loud))]
    assert verify(model("converse")).verdicts[0].verdict == "supported"


def test_a_model_that_is_not_claude_gets_the_schema_in_the_text(bedrock: Bedrock) -> None:
    from backend.app.pipeline.agents.clients import answer

    bedrock.answers = [Answer(f"Here it is:\n```json\n{json.dumps(VERDICTS)}\n```\nDone.")]
    question = Question("amazon.nova", "s", ["u"], ClaimVerdicts, "high", 100, plain=True)
    converse = BedrockClients(settings()).for_role("verifier")
    found = answer(converse, question, ClaimVerdicts, role="judge", meter=UsageMeter())
    assert found == ClaimVerdicts.model_validate(VERDICTS)
    [asked] = bedrock.asked
    assert "outputConfig" not in asked.body and asked.body["system"] == [{"text": "s"}]
    assert '"claimRef"' in asked.body["messages"][0]["content"][-1]["text"]


# --- which client and model -----------------------------------------------------------------------


def test_a_missing_package_stops_the_worker_with_a_way_out(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    for name, package in PACKAGE.items():
        monkeypatch.setitem(sys.modules, package, None)
        monkeypatch.setitem(sys.modules, f"{package}.models", None)
        with pytest.raises(RuntimeError, match="MODEL_CLIENT=converse"):
            BedrockClients(settings(name), bedrock_runtime=object())


def test_mantle_refuses_the_model_ids_of_converse() -> None:
    ids = {"speech_model_id": "global.anthropic.claude-opus-5-5"}
    with pytest.raises(ValueError, match="speech"):
        BedrockClients(settings("mantle", **ids), bedrock_runtime=object())


def test_the_escalation_model_is_reached_over_converse_only_when_enabled(client: str) -> None:
    assert not any("escalation" in role for role in model_ids(settings(client)))
    s = settings(client, escalation_enabled=True)
    assert model_ids(s)["vision_escalation"] == "global.anthropic.claude-fable-5-2"
    clients = BedrockClients(s, bedrock_runtime=object())
    assert type(clients.for_role("verifier_escalation")).__name__ == "ConverseClient"
    assert type(clients.for_role("verifier")).__name__.casefold() == f"{client}client"


# --- frames and embeddings ------------------------------------------------------------------------


def test_a_frame_is_downloaded_once() -> None:
    class Counting(MemoryStore):
        downloads = 0

        def download(self, key: str, path: Path) -> None:
            self.downloads += 1
            super().download(key, path)

    store = Counting()
    store.put_bytes("k", b"jpeg", "image/jpeg")
    images = JobImages(store)
    assert images("k") == images("k") == b"jpeg" and store.downloads == 1


def vector_of(asked: Asked) -> dict[str, Any]:
    params = asked.body["singleEmbeddingParams"]
    size = len(params["text"]["value"]) if "text" in params else 7
    kind = "TEXT" if "text" in params else "IMAGE"
    return {"embeddings": [{"embeddingType": kind, "embedding": [float(size), 1.0]}]}


def test_nova_embeds_texts_and_pictures_in_order(bedrock: Bedrock) -> None:
    from backend.app.adapters.aws.clients import client as aws_client

    bedrock.answers = [vector_of]
    model_id = "amazon.nova-2-multimodal-embeddings-v1:0"
    runtime = aws_client("bedrock-runtime", settings())
    nova = NovaEmbedder(runtime, model_id, lambda key: f"jpeg {key}".encode())
    texts = ["घी", "add sugar", "x" * 9000]
    assert nova.embed_texts(texts) == [[2.0, 1.0], [9.0, 1.0], [8192.0, 1.0]]
    assert nova.embed_texts([]) == [] and len(bedrock.asked) == 3
    assert nova.embed_images(["a.jpg"]) == [[7.0, 1.0]]
    last = bedrock.asked[-1]
    assert last.path == f"/model/{model_id}/invoke"
    assert last.body == {
        "schemaVersion": "nova-multimodal-embed-v1",
        "taskType": "SINGLE_EMBEDDING",
        "singleEmbeddingParams": {
            "embeddingPurpose": "GENERIC_INDEX",
            "embeddingDimension": EMBED_DIMENSION,
            "image": {
                "detailLevel": "STANDARD_IMAGE",
                "format": "jpeg",
                "source": {"bytes": base64.b64encode(b"jpeg a.jpg").decode()},
            },
        },
    }
