"""The whole pipeline in aws mode without AWS: an object store in memory, the fixture's pictures as
a video, and a pretend AWS that answers over HTTP what the recorded fakes answer."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from backend.app.core.settings import Settings
from backend.app.pipeline.fakes import FakeEmbedder, FakeTextModel, FakeVision, MemoryStore
from backend.app.pipeline.fakes.ffmpeg import FakeFrame, FakeVideo
from backend.app.pipeline.fakes.text_model import evidence_in
from backend.app.pipeline.schemas.draft import RecipeDraft
from backend.app.pipeline.schemas.speech import SpeechNormalizationOutput
from backend.app.pipeline.schemas.verdicts import ClaimVerdicts
from backend.app.pipeline.schemas.vision import VisionWindowInput, WindowFrame
from backend.tests.pipeline.bedrockkit import Answer, Asked

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@dataclass
class Store(MemoryStore):
    def delete_prefix(self, prefix: str) -> int:
        gone = self.keys(prefix)
        for key in gone:
            del self.objects[key]
        return len(gone)


def fixture_settings(**changes: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        **{
            "pipeline_mode": "fixture",
            "queue_mode": "local",
            "recipe_bucket": "andaaz-test-bucket",
            **changes,
        },
    )


def aws_settings(**changes: Any) -> Settings:
    ids = ("speech", "vision", "agent", "verifier", "embedding")
    models = {f"{name}_model_id": f"test-{name}" for name in ids}
    return fixture_settings(**{"pipeline_mode": "aws", **models, **changes})


def recorded_video(**changes: Any) -> FakeVideo:
    """The fixture's own pictures as a video."""
    frames = [
        FakeFrame(
            f["tS"],
            Image.open(FIXTURES / "frames" / f"{f['id']}.jpg").convert("RGB"),
            0.9 if f["sampling"] == "scene" else 0.0,
        )
        for f in fixture("frames.json")
    ]
    return FakeVideo(frames, **{"duration_s": 136.4, **changes})


class PretendAws:
    """Answers over HTTP what the recorded fakes answer in fixture mode, so that everything between
    the stages and the network is the code that runs on AWS."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.text, self.vision, self.embedder = FakeTextModel(), FakeVision(), FakeEmbedder()
        self.asked: list[str] = []
        self.transcripts: dict[str, str] = {}

    def __call__(self, asked: Asked) -> Any:
        target = asked.headers.get("X-Amz-Target", "")
        if target:
            return self.transcribe(target.rsplit(".", 1)[-1], asked.body)
        model_id = asked.path.split("/")[2]
        self.asked.append(model_id)
        if asked.path.endswith("/invoke"):
            params = asked.body["singleEmbeddingParams"]
            text = params["text"]["value"] if "text" in params else ""
            return {"embeddings": [{"embedding": self.embedder.embed_texts([text])[0]}]}
        content = asked.body["messages"][0]["content"]
        answer = self.model(model_id, content).model_dump_json(by_alias=True)
        return Answer(answer, usage=(1000, 100, 500, 0))

    def model(self, model_id: str, content: list[dict[str, Any]]) -> Any:
        user = content[0]["text"]
        if model_id == "test-vision":
            shown = [c["text"].split()[1] for c in content[1:] if "text" in c]
            assert len(shown) == sum("image" in c for c in content) > 0
            frames = [WindowFrame(frame_id=f, t_s=0, s3_key="") for f in shown]
            window = evidence_in(user)["windowId"]
            return self.vision.analyze_window(
                VisionWindowInput(
                    window_id=window, mode="describe", frames=frames, system="", user=""
                )
            )
        schema = {
            "test-speech": SpeechNormalizationOutput,
            "test-agent": RecipeDraft,
            "test-verifier": ClaimVerdicts,
        }[model_id]
        return self.text.structured(role="", system="", user=user, schema=schema, effort="")

    def transcribe(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        name = body["TranscriptionJobName"]
        if action == "StartTranscriptionJob":
            self.transcripts[name] = f"{body['OutputKey']}{name}.json"
            self.store.put_json(self.transcripts[name], fixture("transcribe_raw.json"))
        uri = f"https://s3.us-east-1.amazonaws.com/b/{self.transcripts[name]}"
        done = {"TranscriptFileUri": uri}
        return {
            "TranscriptionJob": {
                "TranscriptionJobName": name,
                "TranscriptionJobStatus": "COMPLETED",
                "Transcript": done,
            }
        }
