"""backend/eval (docs/EVALUATION.md): metrics, judges, statistics and the harness's gates."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:  # ``python -m pytest`` adds it, plain ``pytest`` does not
    sys.path.insert(0, str(ROOT))

from app.pipeline.context import CallBudget  # noqa: E402
from app.pipeline.fakes import FakeEmbedder, FakeTextModel  # noqa: E402
from app.pipeline.fakes.text_model import evidence_in  # noqa: E402
from app.pipeline.lexicon.loader import default_lexicon  # noqa: E402

from backend.eval import stats  # noqa: E402
from backend.eval.dataset import EvalError, load_config, load_labels  # noqa: E402
from backend.eval.harness import compare, evaluate, guardrails, regressions  # noqa: E402
from backend.eval.judges.judge import Judge, claims_of  # noqa: E402
from backend.eval.metrics.alignment import alignment_metrics  # noqa: E402
from backend.eval.metrics.asr import asr_metrics, edits, fold  # noqa: E402
from backend.eval.metrics.clarifications import clarification_metrics  # noqa: E402
from backend.eval.metrics.common import best_pairs  # noqa: E402
from backend.eval.metrics.evidence import citation_metrics  # noqa: E402
from backend.eval.metrics.ingredients import ingredient_metrics, match_ingredients  # noqa: E402
from backend.eval.metrics.ops import ops_metrics  # noqa: E402
from backend.eval.metrics.quantities import quantity_metrics, unsupported_exact  # noqa: E402
from backend.eval.metrics.steps import match_steps, step_metrics  # noqa: E402
from backend.eval.metrics.translation import chrf_pp  # noqa: E402
from backend.eval.run_eval import main  # noqa: E402
from backend.eval.runners import (  # noqa: E402
    BudgetReached,
    CachedRunner,
    FixtureRunner,
    LiveRunner,
    Results,
    check_live,
)

LEX = default_lexicon()
EMBED = FakeEmbedder().embed_texts
FIXTURES = ROOT / "contracts" / "fixtures" / "gajar_ka_halwa"
[LABEL] = load_labels("fixture")
BASE, SPLIT = load_config("baseline"), load_config("split_overflow")


def golden() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """(label, recipe, bundle): fresh copies that a test may damage."""
    recipe = json.loads((FIXTURES / "recipe_v1.json").read_text(encoding="utf-8"))
    bundle = json.loads((FIXTURES / "evidence_bundle.json").read_text(encoding="utf-8"))
    return copy.deepcopy(LABEL), recipe, bundle


def foods(label: dict[str, Any], recipe: dict[str, Any], **kw: Any) -> dict[int, int]:
    return match_ingredients(label, recipe, LEX, kw.get("embed", EMBED), 0.8, kw.get("judge"))


# --- metrics ----------------------------------------------------------------------------------


def test_edit_distance_and_folding() -> None:
    assert (
        edits("a b c".split(), "a x c d".split()) == 2
        and edits("", "ab") == 2
        and edits("ab", "") == 2
    )
    assert fold("Gajar, ५०० ग्राम।", LEX) == fold("गाजर 500 ग्राम", LEX)
    assert fold("पाँच ज़रा", LEX) == fold("पांच जरा", LEX)


def test_asr_uses_the_raw_words_for_wer_and_the_corrected_ones_for_terms() -> None:
    label, _, bundle = golden()
    got = asr_metrics(label, bundle["transcript"], LEX)
    assert (
        got["cooking_term_recall"] == 1.0 and 0 < got["wer"] < 0.2
    )  # इलाइची was misheard, then corrected
    for u in bundle["transcript"]["utterances"]:
        u["textCorrected"] = None
    assert asr_metrics(label, bundle["transcript"], LEX)["cooking_term_recall"] < 1.0
    bundle["transcript"]["utterances"] = []
    assert asr_metrics(label, bundle["transcript"], LEX)["wer"] == 1.0


def test_chrf_matches_sacrebleu() -> None:
    """Expected values from sacrebleu 2.x, CHRF(word_order=2)."""
    assert chrf_pp([("add the sugar", "add the sugar")]) == pytest.approx(100.0)
    assert chrf_pp([("now add sugar.", "add the sugar.")]) == pytest.approx(46.198593, abs=1e-4)
    assert chrf_pp([("", "add")]) == 0.0 and chrf_pp([]) is None


def test_ingredients_match_by_id_then_by_embedding_then_by_the_judge() -> None:
    label, recipe, _ = golden()
    assert ingredient_metrics(label, recipe, foods(label, recipe))["ingredient_f1"] == 1.0
    recipe["ingredients"][1] |= {"lexiconId": None, "name": "Clarified butter"}

    def near(score: float) -> Any:
        vectors = {"Clarified butter": [1.0, 0.0], "ghee": [score, (1 - score**2) ** 0.5]}
        return FakeEmbedder(text_vectors=vectors).embed_texts

    assert 1 in foods(label, recipe, embed=near(0.85))
    assert 1 not in foods(label, recipe, embed=near(0.77))
    assert 1 in foods(label, recipe, embed=near(0.77), judge=lambda a, b: True)
    assert 1 not in foods(label, recipe, embed=near(0.77), judge=lambda a, b: False)
    assert 1 not in foods(label, recipe, embed=near(0.70), judge=lambda a, b: True)


def test_an_extra_and_a_missing_ingredient_lower_precision_and_recall() -> None:
    label, recipe, _ = golden()
    recipe["ingredients"][0] |= {"lexiconId": "saffron", "name": "Saffron"}
    got = ingredient_metrics(label, recipe, foods(label, recipe))
    assert (got["ingredient_precision"], got["ingredient_recall"]) == (0.8, 0.8)
    recipe["ingredients"] = []
    assert ingredient_metrics(label, recipe, {})["ingredient_f1"] == 0.0


def test_quantity_statuses_and_amounts() -> None:
    label, recipe, bundle = golden()
    recipe["ingredients"][0]["quantity"]["amount"] = 0.5
    recipe["ingredients"][0]["quantity"]["unit"] = "kg"
    recipe["ingredients"][3]["quantity"] |= {"status": "estimated", "vagueUnit": "pinch"}
    got = quantity_metrics(label, recipe, bundle, foods(label, recipe))
    assert got["amount_accuracy"] == 1.0 and got["status_accuracy"] == 0.8
    assert got["status_matrix"]["unknown->estimated"] == 1


@pytest.mark.parametrize(
    ("quantity", "bad"),
    [
        ({}, False),
        ({"amount": 400.0}, True),
        ({"unit": "kg"}, True),
        ({"unit": "ml"}, True),
        ({"evidenceIds": ["e-0010"]}, True),
        ({"evidenceIds": []}, True),
        ({"status": "estimated"}, True),
        ({"status": "confirmed", "amount": 9.0}, False),
    ],
)
def test_the_unsupported_exact_guardrail_does_not_trust_the_pipeline(
    quantity: Any, bad: bool
) -> None:
    _, recipe, bundle = golden()
    recipe["ingredients"][0]["quantity"] |= quantity
    assert unsupported_exact(recipe, bundle) == (["i-01"] if bad else [])


def test_a_spoken_range_does_not_support_an_exact_amount() -> None:
    _, recipe, bundle = golden()
    said = bundle["transcript"]["utterances"][1]
    said["textOriginal"] = said["textOriginal"].replace("500 gram", "500-600 gram")
    assert unsupported_exact(recipe, bundle) == ["i-01"]


def test_pairs_below_the_minimum_do_not_push_out_a_valid_one() -> None:
    assert best_pairs(np.array([[0.51, 0.45], [0.45, 0.0]]), 0.5) == [(0, 0)]


def test_steps_cover_order_and_time() -> None:
    label, recipe, _ = golden()
    pairs = match_steps(label, recipe, EMBED, 0.5)
    got = step_metrics(label, recipe, pairs)
    assert got["step_coverage"] == 1.0 and got["step_order_tau"] == pytest.approx(1.0)
    assert got["step_start_mae_s"] < 0.2 and got["step_iou"] > 0.9
    for s in recipe["steps"]:
        s["order"] = 7 - s["order"]
    assert step_metrics(label, recipe, pairs)["step_order_tau"] == pytest.approx(-1.0)
    recipe["steps"] = recipe["steps"][:3]
    assert (
        step_metrics(label, recipe, match_steps(label, recipe, EMBED, 0.5))["step_coverage"] == 0.5
    )


def test_alignment_counts_late_and_missing_evidence_and_keeps_silent_actions_visual() -> None:
    label, recipe, bundle = golden()
    got = alignment_metrics(label, recipe, bundle, foods(label, recipe), LEX)
    assert got == {
        "alignment_within_2s": 1.0,
        "alignment_mae_s": 0.0,
        "alignment_missing": 0.0,
        "visual_only_recall": 1.0,
    }
    recipe["steps"][2]["provenance"] = "spoken_and_visual"  # the silent milk, claimed as spoken
    recipe["ingredients"][0]["evidenceIds"] = []
    label["ingredients"][3]["evidence"]["spokenAtS"] = 90.0
    got = alignment_metrics(label, recipe, bundle, foods(label, recipe), LEX)
    assert got["visual_only_recall"] == 0.0 and got["alignment_missing"] == 1.0
    assert got["alignment_within_2s"] == pytest.approx(6 / 8) and got[
        "alignment_mae_s"
    ] == pytest.approx(5.2 / 7)


@pytest.mark.parametrize("damage", ["unknown", "late", "frame", "uncited_step"])
def test_one_bad_citation_breaks_validity(damage: str) -> None:
    _, recipe, bundle = golden()
    assert citation_metrics(recipe, bundle, 136.4)["citation_validity"] == 1.0
    step = recipe["steps"][1]
    if damage == "unknown":
        step["evidenceIds"].append("e-9999")
    elif damage == "late":
        bundle["evidence"][4]["endS"] = 500.0
    elif damage == "frame":
        step["visualCheckpoints"][0]["frameId"] = "f-999999"
    else:
        step["evidenceIds"] = []
    got = citation_metrics(recipe, bundle, 136.4)
    assert got["citation_validity"] < 1.0 and any(
        x.startswith("s-02") for x in got["invalid_citations"]
    )


def test_clarifications_match_by_target_and_kind() -> None:
    label, recipe, _ = golden()
    assert clarification_metrics(label, recipe, {})["clarification_f1"] == 1.0
    extra = copy.deepcopy(recipe["clarifications"][0])
    extra |= {
        "id": "c-02",
        "kind": "missing_info",
        "target": {"type": "step", "id": "s-03", "field": "instruction_en"},
    }
    recipe["clarifications"].append(extra)
    got = clarification_metrics(label, recipe, {2: 2})
    assert (
        got["clarification_precision"],
        got["clarification_recall"],
        got["clarification_burden"],
    ) == (0.5, 1.0, 2.0)
    label["clarificationsExpected"].append({"target": "s3.instruction_en", "kind": "missing_info"})
    assert clarification_metrics(label, recipe, {2: 2})["clarification_f1"] == 1.0
    label["clarificationsExpected"], recipe["clarifications"] = [], []
    assert clarification_metrics(label, recipe, {})["clarification_f1"] == 1.0


def test_cost_is_unknown_until_tokens_are_reported() -> None:
    stages = {
        "vision": {"latency_s": 2.0, "calls_describe": 3.0},
        "validate": {"latency_s": 1.0, "calls": 2.0},
    }
    assert ops_metrics({"stages": stages}) == {
        "latency_s": 3.0,
        "model_calls": 5.0,
        "cost_usd": None,
    }
    stages["validate"] |= {"tokens_in": 1e6, "tokens_out": 1e5}
    assert ops_metrics({"stages": stages})["cost_usd"] == pytest.approx(4.4 + 2.2)


# --- statistics -------------------------------------------------------------------------------


def test_kappa() -> None:
    assert stats.cohen_kappa("aabb", "aabb") == 1.0 and stats.cohen_kappa("aaaa", "aaaa") == 1.0
    assert stats.cohen_kappa("aabb", "abab") == pytest.approx(0.0)
    assert stats.weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    assert stats.weighted_kappa([1, 3, 5], [2, 3, 5]) == pytest.approx(1 - (1 / 3) / (39 / 9))
    near, far = (
        stats.weighted_kappa([1, 3, 5], [2, 3, 5]),
        stats.weighted_kappa([1, 3, 5], [5, 3, 5]),
    )
    assert near > 0.8 > far
    with pytest.raises(ValueError, match="same items"):
        stats.cohen_kappa("a", "ab")


@pytest.mark.parametrize(
    ("judge", "human", "trusted"), [(0.7, 0.8, True), (0.69, 0.5, False), (0.75, 0.9, False)]
)
def test_a_judge_is_trusted_only_when_it_agrees_like_a_human(
    judge: float, human: float, trusted: bool
) -> None:
    assert stats.judge_is_trusted(judge, human) is trusted


def test_bootstrap_interval_is_paired_and_repeatable() -> None:
    a, b = [0.1, 0.9, 0.5, 0.3], [0.2, 1.0, 0.6, 0.4]
    assert stats.paired_delta(a, b) == pytest.approx((0.1, 0.1, 0.1))
    delta, low, high = stats.paired_delta([0, 0, 0, 0], [1, 0, 1, 0])
    assert low < delta == 0.5 < high and stats.paired_delta([0, 0], [1, 0]) == stats.paired_delta(
        [0, 0], [1, 0]
    )


# --- judges -----------------------------------------------------------------------------------


def judge(name: str, score: int = 5, **verdicts: str) -> tuple[Judge, FakeTextModel]:
    def answer(role: str, system: str, user: str, schema: Any) -> dict[str, Any]:
        if schema.__name__ == "JudgeScores":
            fields = ("faithfulness", "completeness", "beginnerClarity", "voicePreservation")
            return {
                **dict.fromkeys(fields, score),
                "justifications": {"x": "secret words"},
                "citedEvidenceIds": [],
            }
        if schema.__name__ == "SameIngredient":
            return {"same": True}
        refs = [c["claimRef"] for c in evidence_in(user)["claims"]]
        return {
            "verdicts": [
                {
                    "claimRef": r,
                    "verdict": verdicts.get(r.replace("-", "_").replace(".", "_"), "supported"),
                    "citedEvidenceIds": [],
                    "rationale": "secret words",
                }
                for r in refs
            ]
        }

    model = FakeTextModel(responder=answer)
    return Judge(name, model, CallBudget(max_llm_calls=50)), model


def test_judges_are_averaged_blind_to_the_config_and_disagreements_go_to_people() -> None:
    (one, model), (two, _) = judge("one", 5), judge("two", 3, i_02_quantity="insufficient")
    report, review = evaluate([LABEL], SPLIT, FixtureRunner(), EMBED, [one, two])
    m = report["videos"][LABEL["videoId"]]
    assert (m["faithfulness"], m["faithfulness.one"], m["faithfulness.two"]) == (4.0, 5.0, 3.0)
    claims = len(claims_of(FixtureRunner().run(LABEL["videoId"], SPLIT).recipe))
    assert (
        m["hallucination_rate"] == pytest.approx(1 / claims / 2)
        and m["checkpoint_precision"] == 1.0
    )
    assert {r["item"] for r in review} == {
        "faithfulness", "completeness", "beginner_clarity", "voice_preservation", "i-02.quantity",
    }  # fmt: skip
    sent = " ".join(c["system"] + c["user"] for c in model.calls)
    assert "split_overflow" not in sent and "baseline" not in sent and "s3Key" not in sent
    assert '"confidence"' not in sent
    assert "secret words" not in json.dumps([report, review])


def test_without_a_judge_the_judged_metrics_are_not_measured_instead_of_zero() -> None:
    report, review = evaluate([LABEL], SPLIT, FixtureRunner(), EMBED)
    assert (
        "faithfulness" not in report["averages"]
        and report["videos"][LABEL["videoId"]]["faithfulness"] is None
    )
    assert review == []


# --- harness ----------------------------------------------------------------------------------


def test_the_synthetic_sample_passes_every_guardrail() -> None:
    report, _ = evaluate([LABEL], SPLIT, FixtureRunner(), EMBED)
    assert report["guardrails"]["passed"] and report["errors"] == {}
    for name in (
        "ingredient_f1",
        "step_coverage",
        "alignment_within_2s",
        "clarification_f1",
        "citation_validity",
    ):
        assert report["averages"][name] == {"mean": 1.0, "videos": 1}, name


def test_the_ab_comparison_sees_the_spoon_the_default_sampling_loses() -> None:
    a, b = (evaluate([LABEL], c, FixtureRunner(), EMBED)[0] for c in (BASE, SPLIT))
    change = compare(a, b)
    assert change["alignment_within_2s"]["delta"] == pytest.approx(0.125)
    assert change["ingredient_f1"]["delta"] == 0.0


class Broken:
    def __init__(self, change: Any) -> None:
        self.change = change

    def run(self, video: str, config: Any) -> Results:
        results = FixtureRunner().run(video, config)
        self.change(results)
        return results


def test_a_guardrail_fails_on_a_bad_recipe_a_crash_or_an_empty_run() -> None:
    def invent(r: Results) -> None:
        r.recipe["ingredients"][1]["quantity"] |= {
            "status": "observed",
            "amount": 1.0,
            "unit": "tbsp",
            "vagueUnit": None,
        }

    def miscite(r: Results) -> None:
        r.recipe["steps"][0]["evidenceIds"].append("e-9999")

    def crash(r: Results) -> None:
        raise RuntimeError("थोड़ा सा घी")

    for change, gate in (
        (invent, "unsupported_exact_is_zero"),
        (miscite, "citations_all_valid"),
        (crash, "no_pipeline_errors"),
    ):
        report, _ = evaluate([LABEL], SPLIT, Broken(change), EMBED)
        assert not report["guardrails"]["passed"] and report["guardrails"][gate] is False
        assert "घी" not in json.dumps(report, ensure_ascii=False)
    assert guardrails({"videos": {}, "errors": {}})["passed"] is False


def test_regressions_use_the_tolerance_and_notice_a_metric_that_vanished() -> None:
    def report(**means: float) -> dict[str, Any]:
        return {"averages": {k: {"mean": v, "videos": 5} for k, v in means.items()}}

    before = report(ingredient_f1=0.9, step_coverage=0.8, faithfulness=4.5)
    assert (
        regressions(report(ingredient_f1=0.88, step_coverage=0.9, faithfulness=4.3), before) == []
    )
    assert regressions(report(ingredient_f1=0.87, step_coverage=0.8), before) == [
        "ingredient_f1: 0.900 -> 0.870",
        "faithfulness: not measured any more",
    ]


def test_results_are_cached_by_what_the_pipeline_did_and_spending_stops_at_the_cap(
    tmp_path: Path,
) -> None:
    cache = CachedRunner(tmp_path)
    live = LiveRunner(FixtureRunner(), cache, cap_usd=2.0)
    video = LABEL["videoId"]
    with pytest.raises(EvalError, match="No recorded results"):
        cache.run(video, BASE)
    first = live.run(video, BASE)
    assert live.spent == pytest.approx(2.45) and cache.run(video, BASE) == first
    assert live.run(video, BASE) == first and live.spent == pytest.approx(2.45)  # cached: free
    with pytest.raises(BudgetReached):
        evaluate(
            [LABEL], SPLIT, live, EMBED
        )  # a spending stop ends the run, it is not a failed video
    assert BASE.digest != SPLIT.digest


def test_live_runs_refuse_to_break_the_rules() -> None:
    with pytest.raises(EvalError, match="must differ"):
        check_live(1, {"EMBEDDING_MODEL_ID": "m", "EVAL_EMBEDDING_MODEL_ID": "m"})
    with pytest.raises(EvalError, match="above EVAL_BUDGET_USD"):
        check_live(10, {})
    assert check_live(5, {}) == 25.0 and check_live(10, {"EVAL_BUDGET_USD": "40"}) == 40.0


# --- labels, configs and the command ----------------------------------------------------------


def test_the_synthetic_label_follows_the_label_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = yaml.safe_load((ROOT / "backend/eval/labels/_schema.yaml").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(LABEL)


def test_configs_change_only_known_options(tmp_path: Path) -> None:
    for path in (ROOT / "backend/eval/configs").glob("*.yaml"):
        assert load_config(path.stem).pipeline.keys() == BASE.pipeline.keys()
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/baseline.yaml").write_text(
        "pipeline: {strip: true}\nthresholds: {step: 1}\n"
    )
    (tmp_path / "configs/typo.yaml").write_text("pipeline: {stripp: false}\n")
    with pytest.raises(EvalError, match="stripp"):
        load_config("typo", tmp_path)
    with pytest.raises(EvalError, match="No config"):
        load_config("../baseline", tmp_path)


def test_a_video_needs_a_label_a_consent_record_and_a_second_reviewer(tmp_path: Path) -> None:
    for folder in ("labels", "consent"):
        (tmp_path / folder).mkdir()
    (tmp_path / "splits.yaml").write_text("dev: [v001_x]\ntest: []\n")
    with pytest.raises(EvalError, match="no label"):
        load_labels("dev", tmp_path)
    (tmp_path / "labels/v001_x.yaml").write_text("{videoId: v001_x, labeler: M1, reviewer: M1}")
    with pytest.raises(EvalError, match="no consent"):
        load_labels("dev", tmp_path)
    (tmp_path / "consent/v001_x.yaml").write_text("{}")
    with pytest.raises(EvalError, match="second member"):
        load_labels("dev", tmp_path)
    (tmp_path / "labels/v001_x.yaml").write_text("{videoId: v001_x, labeler: M1, reviewer: M2}")
    assert [x["videoId"] for x in load_labels("dev", tmp_path)] == ["v001_x"]
    with pytest.raises(EvalError, match="no videos yet"):
        load_labels("test", tmp_path)


def test_the_command_writes_a_report_marked_synthetic_without_any_words_from_the_video(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        main(
            ["--split", "fixture", "--config", "split_overflow", "--compare", "baseline"],
            out=tmp_path,
        )
        == 0
    )
    [report], [page] = list(tmp_path.glob("*.json")), list(tmp_path.glob("*.md"))
    text = report.read_text(encoding="utf-8") + page.read_text(encoding="utf-8")
    assert "Synthetic sample" in text and "Change from baseline" in text
    for s in LABEL["transcript"]:
        assert s["original"] not in text and s["english"] not in text
    capsys.readouterr()
    for args, reason in (
        (["--split", "dev"], "no videos yet"),
        (["--split", "fixture", "--mode", "live"], "G1"),
        (["--config", "nope"], "No config"),
    ):
        assert main(args, out=tmp_path) == 2 and reason in capsys.readouterr().err
