"""The ``vision`` stage body (docs/AI_PIPELINE.md §2.6): windows → describe → classify → vote →
``observations.json``.

Model calls are spent breadth first, in time order, so the outcome never depends on thread timing:
every window gets its describe call before any window gets a second call, and the self-consistency
re-runs come last. What the call budget cannot pay for is recorded, never silently skipped: a window
without a describe call is ``not_analyzed``.

An answer that does not fit the schema is asked for once more, with the errors, after the other
calls of its pass (M3 prompt §14). If that one does not fit either, the stage fails with a retryable
``processing_failed``; a retry the budget cannot pay for leaves the window without that answer.

When the stage itself is run again after such a failure, or after a timeout, the answers that had
arrived are taken from ``model_answers/`` (pipeline/answers.py) and only the missing ones are asked
for. They take nothing from the budget.

Everything the model returns is checked by code (vision/checks.py) and anything it cites must be a
frame it was shown. Observation IDs and times come from code. Logs and metrics carry counts only,
never what was seen or said. ``vision_windows.json`` is written first and ``observations.json``
last, so the latter existing means the stage is done.
"""

from __future__ import annotations

import dataclasses
import itertools
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import ValidationError

from backend.app.contracts.models import VisualObservation
from backend.app.pipeline.agents.calls import CUT_OFF, retry_prompt, schema_errors
from backend.app.pipeline.agents.ports import AnswerCutOff
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.config import (
    MAX_FRAMES_PER_CALL,
    PROMPT_VERSION,
    SC_THRESHOLD,
    SELF_CONSISTENCY_K,
    VISION_CONCURRENCY,
)
from backend.app.pipeline.context import CallBudget, StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import frames_key, observations_key, vision_windows_key
from backend.app.pipeline.lexicon.fuzzy import FuzzyIndex
from backend.app.pipeline.lexicon.loader import Lexicon, default_lexicon
from backend.app.pipeline.schemas.base import wire
from backend.app.pipeline.schemas.vision import (
    Ambiguity,
    Candidate,
    Mode,
    VisionWindowInput,
    VisionWindowOutput,
    VisionWindows,
    VObs,
    WindowFrame,
    WindowRecord,
    WindowStatus,
)
from backend.app.pipeline.speech.normalize_llm import speech_normalized_key
from backend.app.pipeline.usage import ESCALATION
from backend.app.pipeline.vision.checks import BadOutput, Checked, check_output
from backend.app.pipeline.vision.consistency import (
    Calibrate,
    answer_key,
    decide,
    identity,
    top_ingredient,
)
from backend.app.pipeline.vision.ports import VisionModel, VisionRefused
from backend.app.pipeline.vision.prompting import build_prompt, candidate_list, speech_for
from backend.app.pipeline.vision.windows import SourceFrame, Window, build_windows, parse_frames

ROLE = "vision"  # VISION_MODEL_ID
ESCALATION_ROLE = ROLE + ESCALATION  # ESCALATION_MODEL_ID
FAILED = "Visual analysis failed. You can retry."


class VisionStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) this stage uses.
    ``frames.json`` and ``observations.json`` are lists, so unlike ``JsonStore`` the JSON here is
    not limited to objects."""

    def exists(self, key: str) -> bool: ...
    def get_json(self, key: str) -> Any: ...
    def put_json(self, key: str, obj: Any) -> None: ...


T = TypeVar("T")


@dataclass(frozen=True)
class Answer:
    output: VisionWindowOutput | None = None
    why: str | None = None  # why there is no output
    problem: str | None = None  # what did not fit the schema


@dataclass
class _Call:
    """What is needed to ask a window again exactly as it was asked. ``run`` tells the identical
    calls of self-consistency apart."""

    mode: Mode
    system: str
    user: str
    allowed: frozenset[str] | None
    run: int = 0
    question: str = ""  # where the answer is stored
    saved: Answer | None = None  # the answer of an earlier run of the stage


@dataclass
class _State:
    window: Window
    speech: list[dict[str, Any]]
    speech_ids: list[str]  # lexicon ids the cook mentioned in this window
    status: WindowStatus = "analyzed"
    flags: list[str] = field(default_factory=list)
    described: Checked | None = None
    observations: list[VObs] = field(default_factory=list)
    last_call: _Call | None = None
    ambiguity: Ambiguity | None = None
    observation_ids: list[str] = field(default_factory=list)


def _failure(detail: str) -> StageError:
    return StageError("processing_failed", True, FAILED, log_detail=f"vision: {detail}")


# --- inputs --------------------------------------------------------------------------------------


def _read_inputs(
    job_id: str, store: VisionStore
) -> tuple[list[Mapping[str, Any]], dict[str, list[str]], list[SourceFrame]]:
    """(utterances, ingredient ids mentioned per utterance, frames)."""
    for key in (speech_normalized_key(job_id), frames_key(job_id)):
        if not store.exists(key):
            raise _failure(f"{key.rsplit('/', 1)[-1]} missing")
    try:
        speech = store.get_json(speech_normalized_key(job_id))
        utterances = list(speech["transcript"]["utterances"])
        for u in utterances:
            if not (isinstance(u["id"], str) and isinstance(u["textOriginal"], str)):
                raise TypeError("utterance")
            float(u["startS"])
            float(u["endS"])
        mentioned: dict[str, list[str]] = {}
        for item in speech["items"]:
            mentioned[item["utteranceId"]] = [
                m["lexiconId"]
                for m in item["mentions"]
                if m["kind"] == "ingredient" and m.get("lexiconId")
            ]
        frames = parse_frames(store.get_json(frames_key(job_id)))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise _failure(f"malformed input ({type(exc).__name__})") from exc
    return utterances, mentioned, frames


# --- calls ---------------------------------------------------------------------------------------


def _map[T, R](fn: Callable[[T], R], items: Sequence[T], workers: int) -> list[R]:
    """``fn`` over ``items`` with ``workers`` threads; results in the order of ``items``."""
    if workers <= 1 or len(items) <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(fn, items))


def _look_up(answers: SavedAnswers, window: Window, call: _Call, role: str = ROLE) -> _Call:
    """The call with its stored answer, when an earlier run of the stage got one."""
    question = answers.question(
        role,
        mode=call.mode,
        window=window.id,
        system=call.system,
        user=call.user,
        frames=[f.s3_key for f in window.frames],
        run=call.run,
    )
    found = answers.get(question, VisionWindowOutput)
    saved = None
    if found is not None:
        saved = Answer(why="refused") if found.answer is None else Answer(found.answer)
    return dataclasses.replace(call, question=question, saved=saved)


def _ask(vision: VisionModel, window: Window, call: _Call, answers: SavedAnswers) -> Answer:
    if call.saved is not None:
        return call.saved
    request = VisionWindowInput(
        window_id=window.id,
        mode=call.mode,
        system=call.system,
        user=call.user,
        frames=[WindowFrame(frame_id=f.id, t_s=f.t_s, s3_key=f.s3_key) for f in window.frames],
    )
    try:
        output = vision.analyze_window(request)
    except VisionRefused:
        answers.put(call.question, None)
        return Answer(why="refused")
    except ValidationError as exc:
        return Answer(why="bad_output:schema", problem=schema_errors(exc))
    except AnswerCutOff:
        return Answer(why="bad_output:cut_off", problem=CUT_OFF)
    if not isinstance(output, VisionWindowOutput):
        return Answer(why="bad_output:schema", problem="- answer: not a VisionWindowOutput")
    answers.put(call.question, output)
    return Answer(output)


def _ask_all(
    vision: VisionModel,
    asked: Sequence[tuple[_State, _Call]],
    budget: CallBudget,
    concurrency: int,
    counts: dict[str, float],
    saved: SavedAnswers,
    cancelled: Callable[[], bool],
    *,
    required: bool = True,
) -> list[Answer]:
    """The answers to one pass, in order. The caller has taken its calls from the budget; the
    retries are taken here, in the same order, once every first answer is in. A cancelled job stops
    at the next window. When an error ends the pass early, the calls that were not made go back to
    the budget. ``required``: an answer that does not fit even after the retry fails the stage."""
    made = itertools.count()  # its next() is atomic, so the threads can share it

    def ask(pair: tuple[_State, _Call]) -> Answer:
        if cancelled():
            raise StageCancelled()
        if pair[1].saved is None:
            next(made)
        return _ask(vision, pair[0].window, pair[1], saved)

    def ask_each(pairs: Sequence[tuple[_State, _Call]]) -> list[Answer]:
        before = next(made) + 1
        try:
            return _map(ask, pairs, concurrency)
        except BaseException:
            taken = sum(call.saved is None for _, call in pairs)
            budget.give_back("vision", taken - (next(made) - before))
            raise

    answers = ask_each(asked)
    again: list[tuple[int, tuple[_State, _Call]]] = []
    for i, ((st, call), answer) in enumerate(zip(asked, answers, strict=True)):
        if answer.problem is None:
            continue
        if not budget.take("vision"):
            st.flags.append("schema_retry_skipped:call_budget_exhausted")
            continue
        retry = dataclasses.replace(call, user=retry_prompt(call.user, answer.problem))
        again.append((i, (st, retry)))
    counts["calls_schema_retry"] += float(len(again))
    second = ask_each([pair for _, pair in again])
    for (i, (st, call)), answer in zip(again, second, strict=True):
        if answer.problem is not None and required:
            raise _failure(f"{call.mode}: no valid VisionWindowOutput after a retry")
        st.flags.append(f"{call.mode}:schema_retry")
        answers[i] = answer
    return answers


def _check(st: _State, answer: Answer, call: _Call, lexicon: Lexicon, label: str) -> Checked | None:
    """The checked answer, or None (with the reason in ``st.flags``) when there is nothing
    usable."""
    if answer.output is None:
        st.flags.append(f"{label}_{answer.why}")
        return None
    try:
        checked = check_output(
            answer.output,
            window_id=st.window.id,
            frame_ids=[f.id for f in st.window.frames],
            lexicon=lexicon,
            allowed_lexicon_ids=call.allowed,
        )
    except BadOutput as exc:
        st.flags.append(f"{label}_bad_output:{exc}")
        return None
    st.flags += [f"{label}:{flag}" for flag in checked.flags]
    return checked


def _replace_at(items: list[VObs], index: int, new: VObs | None) -> list[VObs]:
    out = list(items)
    if new is None:
        del out[index]
    else:
        out[index] = new
    return out


def _ambiguity(seen: Sequence[VObs], tally: Mapping[str, int], window: Window) -> Ambiguity:
    """What the repeated looks said the top ingredient was, for the clarification the synthesis step
    will write."""
    first = seen[0]
    at_s = min(f.t_s for f in window.frames if f.id in first.frame_ids)
    candidates = []
    for key, votes in tally.items():
        said = next(v for v in seen if answer_key(v) == key)
        candidates.append(Candidate(lexicon_id=said.lexicon_id, label=said.label, votes=votes))
    return Ambiguity(
        at_s=round(at_s, 3),
        candidates=candidates,
        alternatives=list(dict.fromkeys(a for v in seen for a in v.alternatives)),
    )


# --- the stage -----------------------------------------------------------------------------------


def analyze_job_vision(
    job_id: str,
    *,
    store: VisionStore,
    vision: VisionModel,
    budget: CallBudget,
    lexicon: Lexicon | None = None,
    two_pass: bool = True,
    strip: bool = True,
    self_consistency_k: int = SELF_CONSISTENCY_K,
    sc_threshold: float = SC_THRESHOLD,
    calibrate: Calibrate = identity,
    max_frames: int = MAX_FRAMES_PER_CALL,
    concurrency: int = VISION_CONCURRENCY,
    split_overflow: bool = False,
    escalation: VisionModel | None = None,
    answers: SavedAnswers | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """Run ``vision`` for one job. Idempotent: an existing ``observations.json`` is returned without
    any model call. ``escalation`` is the stronger model that looks once at the windows where the
    vote did not decide (ESCALATION_ENABLED)."""
    out_key, windows_key = observations_key(job_id), vision_windows_key(job_id)
    if store.exists(out_key):
        keys = [windows_key, out_key] if store.exists(windows_key) else [out_key]
        return StageOutcome(
            keys,
            "Visual analysis already done.",
            {"reused": 1.0, "observations": float(len(store.get_json(out_key)))},
        )
    started = clock()
    utterances, mentioned, frames = _read_inputs(job_id, store)
    lexicon = lexicon or default_lexicon()
    index = FuzzyIndex(lexicon)
    saved = answers or SavedAnswers(store, job_id)
    by_id = {u["id"]: u for u in utterances}
    counts: dict[str, float] = {
        "calls_describe": 0.0,
        "calls_classify": 0.0,
        "calls_self_consistency": 0.0,
        "calls_schema_retry": 0.0,
    }

    windows = build_windows(
        utterances, frames, max_frames=max_frames, split_overflow=split_overflow
    )
    if not strip:
        windows = [
            dataclasses.replace(w, frames=(max(w.frames, key=lambda f: f.sharpness),))
            if w.frames
            else w
            for w in windows
        ]
    states = [
        _State(
            w,
            speech_for(w, by_id),
            list(dict.fromkeys(i for uid in w.utterance_ids for i in mentioned.get(uid, []))),
        )
        for w in windows
    ]
    counts["frames_not_shown"] = float(
        sum(
            sum(1 for f in frames if w.start_s <= f.t_s <= w.end_s) - len(w.frames) for w in windows
        )
    )

    def ask_all(asked: Sequence[tuple[_State, _Call]]) -> list[Answer]:
        return _ask_all(vision, asked, budget, concurrency, counts, saved, cancelled)

    def new_calls(asked: Sequence[tuple[_State, _Call]]) -> float:
        return float(sum(call.saved is None for _, call in asked))

    # pass 1: describe, one call per window with frames
    if cancelled():
        raise StageCancelled()
    asked: list[tuple[_State, _Call]] = []
    for st in states:
        if not st.window.frames:
            st.status = "no_visual_evidence"
            continue
        system, user = build_prompt(
            "describe", st.window, st.speech, candidate_list(st.speech_ids, lexicon)
        )
        call = _look_up(saved, st.window, _Call("describe", system, user, None))
        if call.saved is None and not budget.take("vision"):
            st.status = "not_analyzed"
            st.flags.append("call_budget_exhausted")
            continue
        asked.append((st, call))
    counts["calls_describe"] = new_calls(asked)
    for (st, call), answer in zip(asked, ask_all(asked), strict=True):
        st.described = _check(st, answer, call, lexicon, "describe")
        if st.described is None:
            st.status = "not_analyzed"
            continue
        st.observations = list(st.described.observations)
        st.last_call = call

    # pass 2: classify the ingredients against lexicon candidates
    if two_pass:
        if cancelled():
            raise StageCancelled()
        second: list[tuple[_State, _Call]] = []
        for st in states:
            first = [o for o in st.observations if o.kind == "ingredient"]
            if st.status != "analyzed" or not first:
                continue
            ids = list(
                dict.fromkeys(
                    [
                        *st.speech_ids,
                        *(o.lexicon_id for o in first if o.lexicon_id),
                        *(c.lexicon_id for o in first for c in index.candidates(o.label)),
                    ]
                )
            )
            system, user = build_prompt(
                "classify", st.window, st.speech, candidate_list(ids, lexicon), st.observations
            )
            allowed = frozenset(i for i in ids if i in lexicon)
            call = _look_up(saved, st.window, _Call("classify", system, user, allowed))
            if call.saved is None and not budget.take("vision"):
                st.flags.append("classify_skipped:call_budget_exhausted")
                continue
            second.append((st, call))
        counts["calls_classify"] = new_calls(second)
        for (st, call), answer in zip(second, ask_all(second), strict=True):
            checked = _check(st, answer, call, lexicon, "classify")
            if checked is None:
                continue
            ingredients = [o for o in checked.observations if o.kind == "ingredient"]
            if ingredients:
                st.observations = [
                    o for o in st.observations if o.kind != "ingredient"
                ] + ingredients
                st.last_call = call
            else:
                st.flags.append("classify_returned_no_ingredients")

    # self-consistency: a vote on the top ingredient of windows that are not sure
    undecided: list[tuple[_State, int]] = []
    if self_consistency_k > 1:
        if cancelled():
            raise StageCancelled()
        unsure: list[tuple[_State, int, list[_Call]]] = []
        for st in states:
            top = top_ingredient(st.observations, calibrate) if st.status == "analyzed" else None
            if (
                top is None
                or st.last_call is None
                or calibrate(st.observations[top].confidence) >= sc_threshold
            ):
                continue
            runs = [
                _look_up(saved, st.window, dataclasses.replace(st.last_call, run=n))
                for n in range(1, self_consistency_k)
            ]
            needed = sum(call.saved is None for call in runs)
            if budget.remaining("vision") < needed:
                st.flags.append("self_consistency_skipped:call_budget_exhausted")
                continue
            for _ in range(needed):
                budget.take("vision")
            unsure.append((st, top, runs))
        reruns = [(st, call) for st, _, runs in unsure for call in runs]
        counts["calls_self_consistency"] = new_calls(reruns)
        looks = iter(ask_all(reruns))
        for st, top, runs in unsure:
            voters: list[VObs | None] = [st.observations[top]]
            for call in runs:
                checked = _check(st, next(looks), call, lexicon, "self_consistency")
                voters.append(
                    None
                    if checked is None
                    else (
                        checked.observations[i]
                        if (i := top_ingredient(checked.observations, calibrate)) is not None
                        else None
                    )
                )
            vote = decide(voters, calibrate)
            winner = voters[vote.winner] if vote.winner is not None else None
            if vote.decided and winner is not None:
                st.observations = _replace_at(st.observations, top, winner)
                st.flags.append("self_consistency:decided")
            else:
                st.observations = _replace_at(st.observations, top, None)
                st.status = "ambiguous"
                st.ambiguity = _ambiguity(
                    [v for v in voters if v is not None], vote.tally, st.window
                )
                st.flags.append("self_consistency:no_majority")
                undecided.append((st, top))

    # escalation: what the vote could not decide. What stays undecided becomes a question to the
    # cook, as it does without this step, so nothing here can fail the job.
    if escalation is not None:
        if cancelled():
            raise StageCancelled()
        harder: list[tuple[_State, int, _Call]] = []
        for st, top in undecided:
            if st.last_call is None:
                continue
            call = _look_up(saved, st.window, st.last_call, ESCALATION_ROLE)
            if call.saved is None and not budget.take("vision"):
                st.flags.append("escalation_skipped:call_budget_exhausted")
                continue
            harder.append((st, top, call))
        pairs = [(st, call) for st, _, call in harder]
        counts["calls_escalation"] = new_calls(pairs)
        found = _ask_all(
            escalation, pairs, budget, concurrency, counts, saved, cancelled, required=False
        )
        for (st, top, call), answer in zip(harder, found, strict=True):
            checked = _check(st, answer, call, lexicon, "escalation")
            best = None if checked is None else top_ingredient(checked.observations, calibrate)
            if checked is None or best is None:
                continue
            named = checked.observations[best]
            if calibrate(named.confidence) < sc_threshold:
                st.flags.append("escalation:not_sure_either")
                continue
            st.observations.insert(top, named)
            st.status, st.ambiguity = "analyzed", None
            st.flags.append("escalation:decided")

    # observation records, IDs and times from code
    times = {f.id: f.t_s for f in frames}
    pending: list[tuple[float, float, int, int, VisualObservation]] = []
    for w_index, st in enumerate(states):
        for o_index, o in enumerate(st.observations):
            shown = [times[f] for f in o.frame_ids]
            record = VisualObservation(
                id="",
                frame_ids=sorted(o.frame_ids, key=lambda f: (times[f], f)),
                start_s=round(min(shown), 3),
                end_s=round(max(shown), 3),
                kind=o.kind,
                label=o.label,
                lexicon_id=o.lexicon_id,
                description=o.description,
                confidence=calibrate(o.confidence),
                uncertainty=o.uncertainty,
            )
            pending.append((record.start_s, record.end_s, w_index, o_index, record))
    pending.sort(key=lambda p: p[:4])
    observations: list[VisualObservation] = []
    for n, (_, _, w_index, _, record) in enumerate(pending, start=1):
        record = record.model_copy(update={"id": f"v-{n:04d}"})
        observations.append(record)
        states[w_index].observation_ids.append(record.id)

    windows_record = VisionWindows(
        job_id=job_id,
        prompt_version=PROMPT_VERSION,
        two_pass=two_pass,
        strip=strip,
        windows=[
            WindowRecord(
                window_id=st.window.id,
                start_s=st.window.start_s,
                end_s=st.window.end_s,
                kind=st.window.kind,
                utterance_ids=list(st.window.utterance_ids),
                frame_ids=[f.id for f in st.window.frames],
                widened=st.window.widened,
                status=st.status,
                flags=list(dict.fromkeys(st.flags)),
                observation_ids=st.observation_ids,
                actions=st.described.actions if st.described else [],
                textures=st.described.textures if st.described else [],
                colors=st.described.colors if st.described else [],
                visible_labels=st.described.visible_labels if st.described else [],
                not_observable=st.described.not_observable if st.described else [],
                ambiguity=st.ambiguity,
            )
            for st in states
        ],
    )
    store.put_json(windows_key, windows_record.wire())
    store.put_json(out_key, [wire(o) for o in observations])

    def n_flags(part: str) -> float:
        return float(sum(part in f for st in states for f in st.flags))

    status = [st.status for st in states]
    metrics = {
        "windows": float(len(states)),
        "windows_analyzed": float(status.count("analyzed")),
        "windows_not_analyzed": float(status.count("not_analyzed")),
        "windows_no_visual_evidence": float(status.count("no_visual_evidence")),
        "windows_ambiguous": float(status.count("ambiguous")),
        "windows_widened": float(sum(st.window.widened for st in states)),
        "frames_shown": float(sum(len(st.window.frames) for st in states)),
        **counts,
        **saved.metrics(),
        "observations": float(len(observations)),
        "dropped_observations": n_flags("observation_dropped"),
        "visual_measurements": n_flags("visual_measurement"),
        "refusals": float(sum(f.endswith("_refused") for st in states for f in st.flags)),
        "latency_s": round(clock() - started, 3),
    }
    detail = f"{len(observations)} things noticed in the video."
    if status.count("not_analyzed"):
        detail += " Some parts of the video were not analyzed."
    return StageOutcome([windows_key, out_key], detail, metrics)
