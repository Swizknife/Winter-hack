"""The ``vision`` stage body (docs/AI_PIPELINE.md §2.6): windows → describe → classify → vote →
``observations.json``.

Model calls are spent breadth first, in time order, so the outcome never depends on thread timing:
every window gets its describe call before any window gets a second call, and the self-consistency
re-runs come last. What the call budget cannot pay for is recorded, never silently skipped: a window
without a describe call is ``not_analyzed``.

An answer that does not fit the schema is asked for once more, with the errors, after the other
calls of its pass (M3 prompt §14). If that one does not fit either, the stage fails with a retryable
``processing_failed``; a retry the budget cannot pay for leaves the window without that answer.

Everything the model returns is checked by code (vision/checks.py) and anything it cites must be a
frame it was shown. Observation IDs and times come from code. Logs and metrics carry counts only,
never what was seen or said. ``vision_windows.json`` is written first and ``observations.json``
last, so the latter existing means the stage is done.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import ValidationError

from backend.app.contracts.models import VisualObservation
from backend.app.pipeline.agents.calls import retry_prompt, schema_errors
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
    """What is needed to ask a window again exactly as it was asked."""

    mode: Mode
    system: str
    user: str
    allowed: frozenset[str] | None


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


def _ask(vision: VisionModel, window: Window, call: _Call) -> Answer:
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
        return Answer(why="refused")
    except ValidationError as exc:
        return Answer(why="bad_output:schema", problem=schema_errors(exc))
    if not isinstance(output, VisionWindowOutput):
        return Answer(why="bad_output:schema", problem="- answer: not a VisionWindowOutput")
    return Answer(output)


def _ask_all(
    vision: VisionModel,
    asked: Sequence[tuple[_State, _Call]],
    budget: CallBudget,
    concurrency: int,
    counts: dict[str, float],
) -> list[Answer]:
    """The answers to one pass, in order. The caller has taken its calls from the budget; the
    retries are taken here, in the same order, once every first answer is in."""

    def ask(pair: tuple[_State, _Call]) -> Answer:
        return _ask(vision, pair[0].window, pair[1])

    answers = _map(ask, asked, concurrency)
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
    second = _map(ask, [pair for _, pair in again], concurrency)
    for (i, (st, call)), answer in zip(again, second, strict=True):
        if answer.problem is not None:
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
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """Run ``vision`` for one job. Idempotent: an existing ``observations.json`` is returned without
    any model call."""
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

    # pass 1: describe, one call per window with frames
    if cancelled():
        raise StageCancelled()
    asked: list[tuple[_State, _Call]] = []
    for st in states:
        if not st.window.frames:
            st.status = "no_visual_evidence"
        elif not budget.take("vision"):
            st.status = "not_analyzed"
            st.flags.append("call_budget_exhausted")
        else:
            system, user = build_prompt(
                "describe", st.window, st.speech, candidate_list(st.speech_ids, lexicon)
            )
            asked.append((st, _Call("describe", system, user, None)))
    counts["calls_describe"] = float(len(asked))
    for (st, call), answer in zip(
        asked, _ask_all(vision, asked, budget, concurrency, counts), strict=True
    ):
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
            if not budget.take("vision"):
                st.flags.append("classify_skipped:call_budget_exhausted")
                continue
            system, user = build_prompt(
                "classify", st.window, st.speech, candidate_list(ids, lexicon), st.observations
            )
            second.append(
                (st, _Call("classify", system, user, frozenset(i for i in ids if i in lexicon)))
            )
        counts["calls_classify"] = float(len(second))
        for (st, call), answer in zip(
            second, _ask_all(vision, second, budget, concurrency, counts), strict=True
        ):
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
    if self_consistency_k > 1:
        if cancelled():
            raise StageCancelled()
        unsure: list[tuple[_State, int, _Call]] = []
        for st in states:
            top = top_ingredient(st.observations, calibrate) if st.status == "analyzed" else None
            if (
                top is None
                or st.last_call is None
                or calibrate(st.observations[top].confidence) >= sc_threshold
            ):
                continue
            if budget.remaining("vision") < self_consistency_k - 1:
                st.flags.append("self_consistency_skipped:call_budget_exhausted")
                continue
            for _ in range(self_consistency_k - 1):
                budget.take("vision")
            unsure.append((st, top, st.last_call))
        reruns = [(st, call) for st, _, call in unsure for _ in range(self_consistency_k - 1)]
        counts["calls_self_consistency"] = float(len(reruns))
        answers = iter(_ask_all(vision, reruns, budget, concurrency, counts))
        for st, top, call in unsure:
            voters: list[VObs | None] = [st.observations[top]]
            for _ in range(self_consistency_k - 1):
                checked = _check(st, next(answers), call, lexicon, "self_consistency")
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
                confidence=o.confidence,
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
