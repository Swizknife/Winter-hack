"""Live mode (docs/EVALUATION.md §6) against the pretend AWS: the real command, the real pipeline,
the real clients. What it must never do: spend more than allowed, send a video without consent,
leave a job's files behind, or put a word from a video into a report."""

# ruff: noqa: E402 - the AWS clients need boto3; without it this file is skipped
from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("boto3")

import yaml
from botocore.exceptions import ClientError

from backend.app.core.settings import Settings
from backend.app.pipeline.calibration import isotonic
from backend.app.pipeline.context import CallBudget
from backend.app.pipeline.fakes import FakeEmbedder, FakeFFmpeg
from backend.app.pipeline.fakes.text_model import evidence_in
from backend.app.pipeline.usage import UsageMeter
from backend.eval import cost, fit_calibration, live, run_eval
from backend.eval.dataset import ROOT, EvalError, load_config
from backend.eval.judges import calibrate
from backend.eval.judges.judge import Judge
from backend.eval.live import BudgetReached, Spend, check_live, settings_for
from backend.eval.recordings import RecordedEmbeddings
from backend.eval.runners import CACHE, CachedRunner, NotRecorded
from backend.tests.pipeline.awskit import PretendAws, Store, aws_settings, recorded_video
from backend.tests.pipeline.bedrockkit import Answer, Asked, Bedrock, HttpError, serve

VIDEOS = ("v001_gajar", "v002_gajar")
LABEL = yaml.safe_load((ROOT / "fixtures/v000_fixture_gajar.yaml").read_text(encoding="utf-8"))
BASE = load_config("baseline")
HOLISTIC = ("faithfulness", "completeness", "beginnerClarity", "voicePreservation")


def eval_settings(**changes: Any) -> Settings:
    return aws_settings(
        **{
            "model_client": "converse",
            "judge_model_id": "test-judge",
            "judge_secondary_model_id": "test-second",
            "eval_embedding_model_id": "cohere.embed-v4:0",
            **changes,
        }
    )


class Aws(PretendAws):
    """Also the judges (the second is one point stricter) and the evaluation's own embedder."""

    def __call__(self, asked: Asked) -> Any:
        if "texts" in asked.body:
            self.asked.append("cohere")
            assert len(asked.body["texts"]) <= 96
            return {"embeddings": {"float": FakeEmbedder().embed_texts(asked.body["texts"])}}
        if "/model/test-judge" in asked.path or "/model/test-second" in asked.path:
            return self.judge(asked)
        return super().__call__(asked)

    def judge(self, asked: Asked) -> Any:
        second = "test-second" in asked.path
        self.asked.append("second" if second else "judge")
        assert ("outputConfig" in asked.body) is not second  # Nova gets the schema as text
        evidence = evidence_in(asked.body["messages"][0]["content"][0]["text"])
        found: dict[str, Any] = {"same": True}
        if "recipe" in evidence:
            found = {
                **dict.fromkeys(HOLISTIC, 4 if second else 5),
                "justifications": dict.fromkeys(HOLISTIC, "secret words"),
                "citedEvidenceIds": [],
            }
        elif "claims" in evidence:
            given = {"verdict": "supported", "citedEvidenceIds": [], "rationale": "secret words"}
            found = {"verdicts": [{"claimRef": c["claimRef"], **given} for c in evidence["claims"]]}
        return Answer(json.dumps(found), usage=(2000, 200, 0, 0))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """An evaluation folder with two labelled, consented videos."""
    made = tmp_path / "eval"
    shutil.copytree(ROOT / "configs", made / "configs")
    for folder in ("labels", "consent"):
        (made / folder).mkdir()
    for video in VIDEOS:
        label, consent = (made / folder / f"{video}.yaml" for folder in ("labels", "consent"))
        label.write_text(yaml.safe_dump({**LABEL, "videoId": video}), encoding="utf-8")
        record = {"videoId": video, "consentVersion": "eval-2026-12-v1", "date": "2026-12-20"}
        consent.write_text(yaml.safe_dump(record), encoding="utf-8")
    (made / "splits.yaml").write_text(f"dev: [{', '.join(VIDEOS)}]\ntest: []\n", encoding="utf-8")
    return made


class World:
    """Everything around the command: the bucket, AWS and the settings."""

    def __init__(self, root: Path, bedrock: Bedrock, patch: pytest.MonkeyPatch) -> None:
        self.root, self.store, self.out = root, Store(), root / "reports"
        for video in VIDEOS:
            self.store.put_bytes(f"eval/videos/{video}.mp4", b"a video", "video/mp4")
        self.aws = Aws(self.store)
        bedrock.answers = [self.aws]
        self.use(patch, eval_settings())

    def use(self, patch: pytest.MonkeyPatch, settings: Settings) -> None:
        real = live.connect

        def connect(*args: Any, **kwargs: Any) -> Any:
            return real(
                *args,
                **kwargs,
                store=self.store,
                media_runner=FakeFFmpeg(recorded_video()),
                sleep=lambda _s: None,
            )

        patch.setattr(run_eval, "live_settings", lambda: settings)
        patch.setattr(run_eval, "connect", connect if real.__module__ == live.__name__ else real)

    def run(self, *args: str) -> int:
        self.aws.asked.clear()
        return run_eval.main(["--split", "dev", *args], root=self.root)

    def report(self, config: str = "baseline") -> dict[str, Any]:
        [path] = self.out.glob(f"*_{config}_dev.json")
        return dict(json.loads(path.read_text(encoding="utf-8")))


@pytest.fixture
def world(root: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    with serve(monkeypatch) as bedrock:
        yield World(root, bedrock, monkeypatch)


# --- the command ----------------------------------------------------------------------------------


def test_a_live_run_is_graded_recorded_and_free_the_second_time(world: World) -> None:
    assert world.run("--mode", "live") == 0
    report = world.report()
    assert report["guardrails"]["passed"] and set(report["videos"]) == set(VIDEOS)
    averages = {name: a["mean"] for name, a in report["averages"].items()}
    assert (averages["faithfulness.primary"], averages["faithfulness.secondary"]) == (5.0, 4.0)
    assert averages["judge_unanswered"] == 0.0 and averages["ingredient_precision"] == 1.0
    assert report["models"]["vision"] == "test-vision"
    assert report["gradedBy"]["secondary"] == "test-second"

    # what it cost: two pipelines and four calls of judges for each video
    judged = 4 * (2000 * 4.40 + 200 * 22) / 1e6 * len(VIDEOS) / 2 * 2
    pipeline = averages["cost_usd"] * len(VIDEOS)
    assert world.aws.asked.count("judge") == world.aws.asked.count("second") == 2 * len(VIDEOS)
    assert report["spentUsd"] == pytest.approx(pipeline + judged, abs=1e-3)

    assert not world.store.keys("jobs/")  # no job is left in the bucket
    assert len(world.store.keys("eval/videos/")) == 2  # and no video was touched

    for mode in ("live", "replay"):
        assert world.run("--mode", mode) == 0 and world.aws.asked == []
        again = world.report()
        assert again["videos"] == report["videos"] and again.get("spentUsd", 0.0) == 0.0


def test_a_report_has_no_words_from_the_videos(world: World) -> None:
    assert world.run("--mode", "live", "--compare", "align_temporal") == 0
    written = " ".join(p.read_text(encoding="utf-8") for p in world.out.iterdir())
    for s in LABEL["transcript"]:
        assert s["original"] not in written and s["english"] not in written
    assert "secret words" not in written and "Change from align_temporal" in written


def test_every_recording_of_a_video_is_in_its_own_folder(world: World) -> None:
    world.run("--mode", "live")
    cache = world.root / CACHE
    assert {p.name for p in cache.iterdir()} == {*VIDEOS, "embeddings", "models.json"}
    assert {p.name for p in (cache / VIDEOS[0]).iterdir()} == {
        "primary",
        "secondary",
        f"{BASE.digest}.json",
    }
    ignored = (ROOT / CACHE / ".gitignore").read_text(encoding="utf-8").split("\n")
    assert "*" in ignored  # and git never sees them


def test_fresh_pays_again_and_so_does_another_model(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.run("--mode", "live", "--no-judges")
    world.run("--mode", "live", "--no-judges", "--fresh")
    assert world.aws.asked.count("test-speech") == len(VIDEOS)
    path = CachedRunner(world.root / CACHE).path(VIDEOS[0], BASE)
    old = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**old, "models": {"vision": "an-older-model"}}), encoding="utf-8")
    world.run("--mode", "live", "--no-judges")
    assert world.aws.asked.count("test-speech") == 1


def test_a_replay_refuses_to_average_runs_of_different_models(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.run("--mode", "live", "--no-judges")
    path = CachedRunner(world.root / CACHE).path(VIDEOS[1], BASE)
    old = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**old, "models": {"vision": "an-older-model"}}), encoding="utf-8")
    assert world.run("--mode", "replay") == 2 and "other models" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"eval_budget_usd": 1}, "above EVAL_BUDGET_USD"),
        ({"eval_embedding_model_id": None}, "EVAL_EMBEDDING_MODEL_ID"),
        ({"judge_model_id": None}, "JUDGE_MODEL_ID"),
        ({"judge_secondary_model_id": "us.anthropic.claude-x"}, "not Claude"),
    ],
)
def test_nothing_is_sent_when_a_rule_is_broken(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, Any],
    reason: str,
) -> None:
    monkeypatch.setattr(run_eval, "live_settings", lambda: eval_settings(**changes))
    assert world.run("--mode", "live") == 2 and reason in capsys.readouterr().err
    assert world.aws.asked == [] and not world.store.keys("jobs/")


def test_a_video_without_consent_or_without_a_file_stops_the_run_before_any_call(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    del world.store.objects[f"eval/videos/{VIDEOS[1]}.mp4"]
    assert world.run("--mode", "live") == 2 and "not in the bucket" in capsys.readouterr().err
    (world.root / "consent" / f"{VIDEOS[0]}.yaml").unlink()
    assert world.run("--mode", "live") == 2 and "no consent" in capsys.readouterr().err
    assert world.aws.asked == []


@pytest.mark.parametrize("config", ["escalation_on", "calibration_isotonic"])
def test_a_config_that_needs_something_says_so_before_any_call(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, config: str, capsys: Any
) -> None:
    monkeypatch.setattr(isotonic, "MODELS", tmp_path)
    assert world.run("--mode", "live", "--config", config) == 2
    wanted = "ESCALATION_MODEL_ID" if config == "escalation_on" else "fit_calibration"
    assert wanted in capsys.readouterr().err and world.aws.asked == []


def test_replaying_without_recordings_says_what_to_do(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.run("--mode", "replay") == 2 and "--mode live" in capsys.readouterr().err


def test_live_mode_needs_a_complete_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    with pytest.raises(EvalError, match="complete .env"):
        live.live_settings()
    monkeypatch.setattr(live, "Settings", lambda: aws_settings(pipeline_mode="fixture"))
    with pytest.raises(EvalError, match="PIPELINE_MODE=aws"):
        live.live_settings()


# --- money ----------------------------------------------------------------------------------------


def test_the_run_stops_when_the_money_is_used_up_and_goes_on_from_the_recordings(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(live, "check_live", lambda *_: None)  # the estimate was too low
    monkeypatch.setattr(run_eval, "live_settings", lambda: eval_settings(eval_budget_usd=0.01))
    assert world.run("--mode", "live") == 2
    assert "Stopped before a judge's call" in capsys.readouterr().err
    assert world.aws.asked.count("test-speech") == 1  # the second video was not started
    monkeypatch.setattr(run_eval, "live_settings", lambda: eval_settings())
    assert world.run("--mode", "live") == 0
    assert world.aws.asked.count("test-speech") == 1  # and the first one was not paid for again


def test_a_failed_run_is_paid_for_cleaned_up_and_named(world: World) -> None:
    answer = world.aws.model

    def failing(model_id: str, content: list[dict[str, Any]]) -> Any:
        if model_id == "test-agent":
            raise ConnectionAbortedError
        return answer(model_id, content)

    world.aws.model = failing  # type: ignore[method-assign]
    assert world.run("--mode", "live", "--no-judges") == 1
    report = world.report()
    assert set(report["errors"]) == set(VIDEOS) and not report["guardrails"]["passed"]
    assert report["spentUsd"] > 0.05  # speech and vision were paid for
    assert not world.store.keys("jobs/") and not (world.root / CACHE / VIDEOS[0]).exists()


def test_the_estimate_counts_runs_and_results_to_judge() -> None:
    settings = eval_settings(eval_budget_usd=10)
    check_live(3, 3, settings)
    with pytest.raises(EvalError, match=r"\$10.64"):
        check_live(4, 4, settings)
    check_live(0, 40, settings)  # all recorded: only judges are left
    same = settings.model_copy(update={"embedding_model_id": "cohere.embed-v4:0"})
    with pytest.raises(EvalError, match="must differ"):
        check_live(1, 1, same)


def test_a_budget_is_checked_before_and_not_after() -> None:
    spend = Spend(1.0)
    spend.add(0.99)
    spend.check("anything")
    spend.add(0.5)
    with pytest.raises(BudgetReached, match=r"\$1.49 of EVAL_BUDGET_USD=\$1.00"):
        spend.check("v003")


def metrics(**stages: dict[str, float]) -> dict[str, Any]:
    return {"stages": stages}


def test_the_cost_of_a_job_by_hand() -> None:
    job = metrics(
        normalize={"duration_s": 180.0, "no_audio": 0.0},
        transcribe={"utterances": 20.0},
        vision={
            "tokens_in": 100_000.0,
            "tokens_out": 10_000.0,
            "tokens_cache_read": 50_000.0,
            "tokens_cache_write": 2_000.0,
            "escalation_tokens_in": 10_000.0,
            "escalation_tokens_out": 1_000.0,
        },
        align={"texts_embedded": 200.0, "images_embedded": 150.0},
    )
    found = cost.job_cost(job)
    assert found is not None
    assert found["transcribe"]["transcribe"] == pytest.approx(3 * 0.024)
    assert found["vision"]["models"] == pytest.approx(0.44 + 0.22 + 0.011 + 0.011)
    assert found["vision"]["escalation"] == pytest.approx(0.08 + 0.04)
    assert found["align"]["embeddings"] == pytest.approx(200 * 40 * 0.135e-6 + 0.015)
    assert cost.total_usd(job) == pytest.approx(sum(sum(p.values()) for p in found.values()))
    silent = metrics(normalize={"duration_s": 180.0, "no_audio": 1.0}, vision={"tokens_in": 0.0})
    assert cost.total_usd({"stages": {**silent["stages"], "transcribe": {}}}) == 0.0


def test_a_replay_has_no_cost_rather_than_none_at_all(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cost.job_cost(metrics(vision={"windows": 3.0})) is None
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(metrics(vision={"windows": 3.0})), encoding="utf-8")
    assert cost.main([str(path)]) == 2
    path.write_text(json.dumps(metrics(vision={"tokens_in": 1e6})), encoding="utf-8")
    assert cost.main([str(path)]) == 0 and "**4.4000**" in capsys.readouterr().out


# --- the parts ------------------------------------------------------------------------------------


def test_a_config_becomes_settings() -> None:
    settings = eval_settings(escalation_model_id="test-strong")
    plain = settings_for(BASE, settings)
    assert plain.vision_two_pass and plain.vision_strip and plain.asr_correction
    assert not plain.calibration and not plain.escalation_enabled
    high = settings_for(load_config("effort_xhigh"), settings)
    assert high.model_effort_vision.value == "xhigh" and high.model_effort_speech.value == "medium"
    assert settings_for(load_config("sampling_coarse"), settings).sampling == "coarse"
    assert settings_for(load_config("escalation_on"), settings).escalation_enabled
    own = {**BASE.pipeline, "models": {"speech": "cheaper"}}
    changed = settings_for(type(BASE)("own", own, BASE.thresholds), settings)
    assert (changed.speech_model_id, changed.vision_model_id) == ("cheaper", "test-vision")
    for bad in ({"models": {"cook": "x"}}, {"effort": {"vision": "enormous"}}):
        with pytest.raises(EvalError, match="own"):
            settings_for(type(BASE)("own", {**BASE.pipeline, **bad}, BASE.thresholds), settings)


def test_env_example_does_not_contradict_the_baseline() -> None:
    """What is measured as the baseline must be what the app does. A flag that the file leaves out
    is not checked: docs/MODEL_STRATEGY.md §4 gives its value."""
    example = (ROOT.parents[1] / ".env.example").read_text(encoding="utf-8")
    lines = [line.split("#")[0].strip() for line in example.splitlines()]
    env = dict(line.split("=", 1) for line in lines if "=" in line)
    p = BASE.pipeline
    wanted = {
        "ASR_CORRECTION": p["asr_correction"],
        "SAMPLING": p["sampling"],
        "VISION_STRIP": p["strip"],
        "VISION_TWO_PASS": p["two_pass"],
        "ALIGN_MODE": p["align_mode"],
        "SELF_CONSISTENCY_K": p["self_consistency_k"],
        "ESCALATION_ENABLED": p["escalation"],
        **{f"MODEL_EFFORT_{role.upper()}": effort for role, effort in p["effort"].items()},
    }
    assert {"SELF_CONSISTENCY_K", "ESCALATION_ENABLED", "MODEL_EFFORT_VISION"} <= set(env)
    assert {n: env[n] for n in wanted if n in env} == {
        n: str(v).lower() for n, v in wanted.items() if n in env
    }


def test_embeddings_are_asked_for_once_and_empty_texts_never(tmp_path: Path) -> None:
    asked: list[list[str]] = []

    class Runtime:
        def invoke_model(self, **call: Any) -> Any:
            texts = json.loads(call["body"])["texts"]
            asked.append(texts)
            vectors = [[float(len(t))] * live.COHERE_DIMENSION for t in texts]
            return {
                "body": type("Body", (), {"read": lambda _: json.dumps({"embeddings": vectors})})()
            }

    embed = live.CohereEmbedder(Runtime(), "cohere.embed-v4:0", lambda _s: None).embed_texts
    recorded = RecordedEmbeddings(tmp_path, "cohere.embed-v4:0", embed)
    texts = [f"text {i}" for i in range(100)]
    found = recorded([*texts, "", "text 1"])
    assert [len(a) for a in asked] == [96, 4] and "" not in asked[0] + asked[1]
    assert found[100] == [0.0] * live.COHERE_DIMENSION and found[101] == found[1]
    assert RecordedEmbeddings(tmp_path, "cohere.embed-v4:0", None)(texts) == found[:100]
    with pytest.raises(NotRecorded):
        RecordedEmbeddings(tmp_path, "another", None)(texts)


def test_a_busy_judge_is_asked_again(world: World) -> None:
    real, seen = world.aws.judge, [0]

    def judge(asked: Asked) -> Any:
        seen[0] += 1
        return HttpError(429, "ThrottlingException") if seen[0] == 1 else real(asked)

    world.aws.judge = judge  # type: ignore[method-assign]
    assert world.run("--mode", "live") == 0
    assert world.report()["averages"]["judge_unanswered"]["mean"] == 0.0


def test_a_judge_that_this_login_may_not_use_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.aws.judge = lambda _: HttpError(403, "AccessDeniedException")  # type: ignore[method-assign]
    assert world.run("--mode", "live") == 2
    assert "does not let this login" in capsys.readouterr().err


def test_a_judge_that_stays_busy_leaves_its_metrics_out() -> None:
    calls: list[str] = []

    class Busy:
        def structured(self, *, role: str, **_: Any) -> Any:
            calls.append(role)
            raise ClientError({"Error": {"Code": "ThrottlingException"}}, "ConverseStream")

    paid = live.PaidText(Busy(), UsageMeter(), Spend(1.0), lambda _s: None)
    judge = Judge("primary", paid, CallBudget()).for_video("v001")
    assert judge.same_ingredient("ghee", "butter") is False
    assert judge.unanswered == 1 and calls == ["judge"] * 3


# --- calibration ----------------------------------------------------------------------------------


def test_the_curve_is_fitted_on_recorded_dev_videos_only(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    assert fit_calibration.main(root=world.root, out=tmp_path) == 2
    assert "Run it live once" in capsys.readouterr().err
    world.run("--mode", "live", "--no-judges")
    assert fit_calibration.main(root=world.root, out=tmp_path) == 2
    assert "not enough" in capsys.readouterr().err  # two videos are no basis for a curve

    monkeypatch.setattr(fit_calibration, "MIN_VIDEOS", 2)
    monkeypatch.setattr(fit_calibration, "MIN_SAMPLES", 4)
    path = CachedRunner(world.root / CACHE).path(VIDEOS[0], BASE)
    run = json.loads(path.read_text(encoding="utf-8"))
    wrong = {**run["bundle"]["observations"][0], "kind": "ingredient", "lexiconId": "potato"}
    run["bundle"]["observations"].append({**wrong, "confidence": 0.3})
    path.write_text(json.dumps(run), encoding="utf-8")
    assert fit_calibration.main(root=world.root, out=tmp_path) == 0
    curve = isotonic.load("vision", tmp_path)
    assert curve(0.3) == 0.0 and curve(0.95) == 1.0
    assert (curve.model_id, curve.prompt_version, curve.videos) == ("test-vision", "v1", 2)


def test_judges_are_compared_with_two_people_on_thirty_items(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world.run("--mode", "live")
    assert calibrate.main(["sheet"], root=world.root) == 0
    sheet = world.root / CACHE / "rating_sheet.csv"
    with sheet.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 30 and len({(r["video"], r["item"]) for r in rows}) == 30
    assert "baseline" not in sheet.read_text(encoding="utf-8")

    copies = []
    for person, strict in (("a", 0), ("b", 4)):
        copy = tmp_path / f"{person}.csv"
        with copy.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, calibrate.COLUMNS)
            writer.writeheader()
            for n, row in enumerate(rows):
                holistic = row["item"] in calibrate.HOLISTIC
                verdict = "insufficient" if n < strict else "Supported "
                writer.writerow({**row, "score": "5" if holistic else verdict})
        copies.append(str(copy))
    capsys.readouterr()
    assert calibrate.main(["table", *copies], root=world.root) == 0
    page = capsys.readouterr().out
    assert "| primary | claims |" in page and "| secondary | scores (1-5) |" in page
    assert LABEL["transcript"][0]["original"] not in page

    Path(copies[0]).write_text(sheet.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
    assert calibrate.main(["table", *copies], root=world.root) == 2
    assert "no usable score" in capsys.readouterr().err


def test_a_judge_is_trusted_only_on_enough_items_and_enough_agreement() -> None:
    people = {("v", f"i-{n:02d}.name"): "supported" if n % 3 else "insufficient" for n in range(12)}
    contrary = {k: "contradicted" if v == "supported" else v for k, v in people.items()}
    rows = calibrate.table(people, dict(people), {"good": dict(people), "bad": contrary})
    claims = {r["judge"]: r for r in rows if r["metric"] == "claims"}
    assert claims["good"]["trusted"] is True and claims["good"]["judgeHuman"] == 1.0
    assert claims["bad"]["trusted"] is False and "human-only" in calibrate.markdown(rows)
    few = dict(list(people.items())[:5])
    [row] = calibrate.table(few, few, {"good": few})
    assert row["trusted"] is None
    with pytest.raises(EvalError, match="same items"):
        calibrate.table(few, people, {})


def test_a_cell_is_never_a_formula() -> None:
    assert calibrate._cell("=1+1") == "'=1+1" and calibrate._cell("ghee") == "ghee"
