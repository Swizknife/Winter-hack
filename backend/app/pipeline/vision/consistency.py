"""Self-consistency for ambiguous windows (docs/AI_PIPELINE.md §2.6; MODEL_STRATEGY §4 row 7).

When the top ingredient of a window is below ``SC_THRESHOLD`` (after calibration) the same call is made ``k - 1`` more
times and the answers vote on what that ingredient is. No sampling parameters are involved (Opus 5.5 rejects them):
the runs differ because the model's thinking differs. A strict majority of the runs that named an ingredient decides.
Fewer than two such runs, or no majority, means the window is ambiguous.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.pipeline.lexicon.loader import match_key
from app.pipeline.schemas.vision import VObs

Calibrate = Callable[[float], float]


def identity(confidence: float) -> float:
    return confidence


def top_ingredient(observations: Sequence[VObs], calibrate: Calibrate = identity) -> int | None:
    """The index of the ingredient observation with the highest calibrated confidence (the first on ties)."""
    best: int | None = None
    for i, o in enumerate(observations):
        if o.kind != "ingredient":
            continue
        if best is None or calibrate(o.confidence) > calibrate(observations[best].confidence):
            best = i
    return best


def answer_key(o: VObs) -> str:
    """What a run says the ingredient is: its lexicon id, else its folded label."""
    return o.lexicon_id or f"label:{match_key(o.label)}"


@dataclass(frozen=True)
class Vote:
    decided: bool
    winner: int | None                # index into the voters that named the winning key (highest confidence)
    tally: dict[str, int]             # answer key → votes, most votes first


def decide(voters: Sequence[VObs | None], calibrate: Calibrate = identity) -> Vote:
    """``voters``: each run's top ingredient, or None when that run named none (an abstention)."""
    named = [(i, o) for i, o in enumerate(voters) if o is not None]
    counts = Counter(answer_key(o) for _, o in named)
    tally = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
    if len(named) < 2 or not tally:
        return Vote(False, None, tally)
    key, votes = next(iter(tally.items()))
    if votes * 2 <= len(named):
        return Vote(False, None, tally)
    backers = [(i, o) for i, o in named if answer_key(o) == key]
    winner = max(backers, key=lambda io: (calibrate(io[1].confidence), -io[0]))[0]
    return Vote(True, winner, tally)
