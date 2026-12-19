"""Matching and grouping (docs/AI_PIPELINE.md §2.7).

Matching:

1. Candidate pairs: every (utterance, observation) whose time ranges are within ``pad_s`` of each
   other.
2. Local time blocks: candidate pairs that share an utterance or an observation form one block.
3. Hungarian assignment (``scipy.optimize.linear_sum_assignment``) on ``1 - score`` in each block. A
   pair scoring below ``min_score`` is not matched, and it does not compete either: it counts as 0,
   so it cannot push out a valid pair. It runs twice: first for actions and ingredients, then for
   the other kinds with the utterances that are left. In one run, "add a little ghee" can go to the
   spoon and the ghee to the next sentence, because that total is higher.

Grouping into events. An event is ``spoken_and_visual`` only when it holds a matched pair:

4. Each matched pair is an event.
5. Companions (added here): matching is one to one, but a model often reports one moment twice
   ("ghee" and "add ghee"). An unmatched action or ingredient joins a matched pair when its own
   score with that utterance reaches ``min_score`` and the cook named that same ingredient.
   Otherwise the recipe would say "seen, not mentioned" of something said.
6. Any other unmatched action or ingredient is a visual-only event, even when somebody is talking
   about something else at that moment (§0 rule 5). Visual-only events that share a moment become
   one.
7. An unmatched utterance with cooking content that overlaps a matched pair joins it (the cook keeps
   stirring while a second sentence is said); otherwise it is a spoken-only event.
8. Context: an unmatched utensil, texture, color, label text or transition joins the event with a
   picture that it overlaps most, else the nearest one within ``pad_s``. It never turns a
   spoken-only event into a visual one.

Every choice is made on times fixed before that step, and on sorted input, so the result never
depends on input order.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment  # type: ignore[import-untyped, unused-ignore]

from backend.app.pipeline.alignment.score import Parts, Seen, Speech, gap_s

VISUAL_EVENT_KINDS = frozenset({"action", "ingredient"})


@dataclass(frozen=True)
class Scored:
    u: Speech
    o: Seen
    parts: Parts
    score: float


@dataclass
class RawEvent:
    start_s: float
    end_s: float
    utterance_ids: set[str] = field(default_factory=set)
    observation_ids: set[str] = field(default_factory=set)
    scores: list[float] = field(
        default_factory=list
    )  # of the matched pair; empty when nothing was matched

    def cover(self, item: Speech | Seen) -> None:
        self.start_s, self.end_s = min(self.start_s, item.start_s), max(self.end_s, item.end_s)


@dataclass(frozen=True)
class Grouping:
    events: list[RawEvent]  # in time order
    companions: list[str]  # observations that joined a pair under rule 5
    utterances_without_event: list[str]
    observations_without_event: list[str]


def _blocks(pairs: Sequence[Scored]) -> list[list[Scored]]:
    """Connected components of the candidate graph."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in pairs:
        parent[find(f"u:{p.u.id}")] = find(f"o:{p.o.id}")
    groups: dict[str, list[Scored]] = {}
    for p in pairs:
        groups.setdefault(find(f"u:{p.u.id}"), []).append(p)
    return list(groups.values())


def match(pairs: Sequence[Scored], min_score: float) -> list[Scored]:
    """The matched pairs, in time order of their utterances."""
    valid = [p for p in pairs if p.score >= min_score]
    first = _assign([p for p in valid if p.o.kind in VISUAL_EVENT_KINDS])
    taken = {p.u.id for p in first}
    second = _assign(
        [p for p in valid if p.o.kind not in VISUAL_EVENT_KINDS and p.u.id not in taken]
    )
    return sorted(first + second, key=lambda p: (p.u.start_s, p.u.id))


def _assign(pairs: Sequence[Scored]) -> list[Scored]:
    chosen: list[Scored] = []
    for block in _blocks(pairs):
        us = sorted({p.u.id for p in block})
        os_ = sorted({p.o.id for p in block})
        by_cell = {(us.index(p.u.id), os_.index(p.o.id)): p for p in block}
        score = np.zeros((len(us), len(os_)))
        for cell, p in by_cell.items():
            score[cell] = p.score
        rows, cols = linear_sum_assignment(1.0 - score)
        chosen += [
            by_cell[cell]
            for cell in zip(rows.tolist(), cols.tolist(), strict=True)
            if cell in by_cell
        ]
    return chosen


def group(
    speech: Sequence[Speech],
    seen: Sequence[Seen],
    scored: Sequence[Scored],
    matched: Sequence[Scored],
    pad_s: float,
    min_score: float,
) -> Grouping:
    speech = sorted(speech, key=lambda u: (u.start_s, u.id))
    seen = sorted(seen, key=lambda o: (o.start_s, o.end_s, o.id))
    paired = {
        p.u.id: RawEvent(
            min(p.u.start_s, p.o.start_s), max(p.u.end_s, p.o.end_s), {p.u.id}, {p.o.id}, [p.score]
        )
        for p in matched
    }
    used_o = {p.o.id for p in matched}

    supports: dict[str, Scored] = {}  # rule 5: observation id → its best supporting pair
    for s in sorted(scored, key=lambda s: (-s.score, s.u.start_s, s.u.id)):
        if (
            s.o.id not in used_o
            and s.o.kind in VISUAL_EVENT_KINDS
            and s.u.id in paired
            and s.score >= min_score
            and s.parts.lexicon == 1.0
        ):
            supports.setdefault(s.o.id, s)
    for oid, s in supports.items():
        paired[s.u.id].observation_ids.add(oid)
        paired[s.u.id].cover(s.o)

    visual: list[RawEvent] = []  # rule 6
    context: list[Seen] = []
    for o in seen:
        if o.id in used_o or o.id in supports:
            continue
        if o.kind not in VISUAL_EVENT_KINDS:
            context.append(o)
        elif visual and o.start_s <= visual[-1].end_s:
            visual[-1].observation_ids.add(o.id)
            visual[-1].cover(o)
        else:
            visual.append(RawEvent(o.start_s, o.end_s, set(), {o.id}))

    joins: list[tuple[RawEvent, Speech | Seen]] = []
    spoken: list[RawEvent] = []  # rule 7
    silent: list[str] = []
    pairs = list(paired.values())
    for u in speech:
        if u.id in paired:
            continue
        if not u.has_content:
            silent.append(u.id)
        elif (near := _nearest(pairs, u, 0.0)) is not None and _overlap(near, u) > 0:
            joins.append((near, u))
        else:
            spoken.append(RawEvent(u.start_s, u.end_s, {u.id}, set()))
    for event, item in joins:
        event.utterance_ids.add(item.id)
        event.cover(item)

    joins = []  # rule 8
    loose: list[str] = []
    for o in context:
        target = _nearest([*pairs, *visual], o, pad_s)
        if target is None:
            loose.append(o.id)
        else:
            joins.append((target, o))
    for event, item in joins:
        event.observation_ids.add(item.id)
        event.cover(item)

    events = sorted(
        [*pairs, *visual, *spoken],
        key=lambda e: (e.start_s, e.end_s, min(e.utterance_ids | e.observation_ids)),
    )
    return Grouping(events, sorted(supports), silent, loose)


def _overlap(e: RawEvent, item: Speech | Seen) -> float:
    return min(e.end_s, item.end_s) - max(e.start_s, item.start_s)


def _nearest(events: Sequence[RawEvent], item: Speech | Seen, pad_s: float) -> RawEvent | None:
    """The event ``item`` overlaps most; else the closest within ``pad_s``. Ties go to the earlier
    event."""
    best: RawEvent | None = None
    best_key: tuple[float, float, float, float] | None = None
    for e in events:
        gap = gap_s(e.start_s, e.end_s, item.start_s, item.end_s)
        key = (-max(_overlap(e, item), 0.0), gap, e.start_s, e.end_s)
        if gap <= pad_s and (best_key is None or key < best_key):
            best, best_key = e, key
    return best
