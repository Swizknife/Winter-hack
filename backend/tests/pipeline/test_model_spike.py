"""The G1 spike (docs/MODEL_STRATEGY.md §2): do the models on real AWS do what the adapters expect?

    uv run pytest -m aws backend/tests/pipeline/test_model_spike.py -rA

It needs AWS credentials and the model IDs in ``.env``, and costs a few cents. Nothing of a user
goes into it: the pictures are drawn here and the sentences are made up. Record which clients
passed in CHANGELOG.md (pending decision P-3); the worker uses the one that MODEL_CLIENT names.

A refusal cannot be provoked decently, so how one is handled is tested without AWS, in
``test_bedrock.py``.
"""

# ruff: noqa: E402 - without boto3 this file is skipped
from __future__ import annotations

import importlib.util
import io
import math

import pytest

pytest.importorskip("boto3")

from botocore.exceptions import ClientError
from PIL import Image as Pillow
from pydantic import ValidationError

from backend.app.adapters.aws.clients import client as aws_client
from backend.app.core.settings import ModelClient, Settings
from backend.app.pipeline.agents.clients import Image, Question, answer
from backend.app.pipeline.agents.models import BedrockClients
from backend.app.pipeline.config import EMBED_DIMENSION
from backend.app.pipeline.embeddings.nova import NovaEmbedder
from backend.app.pipeline.schemas.base import SchemaModel
from backend.app.pipeline.schemas.draft import RecipeDraft
from backend.app.pipeline.schemas.speech import SpeechNormalizationOutput
from backend.app.pipeline.schemas.verdicts import ClaimVerdicts
from backend.app.pipeline.schemas.vision import VisionWindowOutput
from backend.app.pipeline.usage import UsageMeter

pytestmark = pytest.mark.aws
COLOURS = ["red", "green", "blue", "yellow", "black", "white", "orange", "purple"]
ROLE = "vision"


class Colours(SchemaModel):
    colours: list[str]


def jpeg(colour: str) -> bytes:
    out = io.BytesIO()
    Pillow.new("RGB", (256, 256), colour).save(out, "JPEG")
    return out.getvalue()


@pytest.fixture(scope="module")
def configured() -> Settings:
    try:
        settings = Settings()
    except ValidationError:
        pytest.skip("there is no complete .env")
    if not settings.vision_model_id:
        pytest.skip("VISION_MODEL_ID is not set")
    return settings


@pytest.fixture(params=["converse", "mantle", "strands"])
def settings(request: pytest.FixtureRequest, configured: Settings) -> Settings:
    package = {"mantle": "anthropic", "strands": "strands"}.get(request.param)
    if package and importlib.util.find_spec(package) is None:
        pytest.skip(f"{package} is not installed")
    assert configured.vision_model_id
    bare = "anthropic." + configured.vision_model_id.split("anthropic.", 1)[-1]
    model_id = bare if request.param == "mantle" else configured.vision_model_id
    roles = ("speech", "vision", "agent", "verifier")
    changes = {f"{role}_model_id": model_id for role in roles}
    return configured.model_copy(
        update={**changes, "model_client": ModelClient(request.param), "escalation_enabled": False}
    )


def question(model_id: str | None, schema: type[SchemaModel], *parts: str | Image) -> Question:
    return Question(
        model_id=model_id or "",
        system="You answer in the given JSON form and say nothing else.",
        parts=parts,
        schema=schema,
        effort="low",
        max_tokens=4000,
    )


def test_eight_pictures_are_seen_in_order(settings: Settings) -> None:
    parts: list[str | Image] = ["Name the one colour of each picture, in order, in English."]
    for n, colour in enumerate(COLOURS):
        parts += [f"Picture {n + 1}", Image(jpeg(colour))]
    meter = UsageMeter()
    client = BedrockClients(settings).for_role(ROLE)
    assert type(client).__name__.casefold() == f"{settings.model_client}client"
    asked = question(settings.vision_model_id, Colours, *parts)
    found = answer(client, asked, Colours, role=ROLE, meter=meter)
    assert [c.casefold() for c in found.colours] == COLOURS
    used = meter.read()[ROLE]
    assert used.calls == 1 and used.tokens_in + used.cache_read > 0 and used.tokens_out > 0


@pytest.mark.parametrize(
    "schema",
    [SpeechNormalizationOutput, VisionWindowOutput, RecipeDraft, ClaimVerdicts],
    ids=lambda s: s.__name__,
)
def test_bedrock_accepts_our_schemas(settings: Settings, schema: type[SchemaModel]) -> None:
    """The first use of a schema is slow (it is compiled), later ones are not."""
    client = BedrockClients(settings).for_role(ROLE)
    text = "There is no evidence. Give the emptiest answer the form allows."
    asked = question(settings.vision_model_id, schema, text)
    assert answer(client, asked, schema, role=ROLE, meter=UsageMeter())


def test_a_sampling_parameter_is_refused(configured: Settings) -> None:
    """Why self-consistency repeats the call instead of raising a temperature."""
    with pytest.raises(ClientError) as caught:
        aws_client("bedrock-runtime", configured).converse(
            modelId=configured.vision_model_id,
            messages=[{"role": "user", "content": [{"text": "Say hello."}]}],
            inferenceConfig={"maxTokens": 100, "temperature": 0.5},
        )
    assert caught.value.response["Error"]["Code"] == "ValidationException"


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (math.hypot(*a) * math.hypot(*b))


def test_nova_puts_text_and_pictures_in_one_space(configured: Settings) -> None:
    if not configured.embedding_model_id:
        pytest.skip("EMBEDDING_MODEL_ID is not set")
    nova = NovaEmbedder(
        aws_client("bedrock-runtime", configured), configured.embedding_model_id, jpeg
    )
    hindi, english, other = nova.embed_texts(
        ["गाजर को कद्दूकस कर लो", "Grate the carrots", "The train leaves at nine"]
    )
    assert len(hindi) == EMBED_DIMENSION
    assert cosine(hindi, english) > cosine(hindi, other)
    [red] = nova.embed_images(["red"])
    said_red, said_blue = nova.embed_texts(["a plain red picture", "a plain blue picture"])
    assert cosine(red, said_red) > cosine(red, said_blue)
