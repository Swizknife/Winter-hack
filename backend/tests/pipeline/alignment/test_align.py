"""alignment/align.py and alignment/evidence.py (docs/AI_PIPELINE.md §2.7): matching, grouping,
evidence IDs."""

from __future__ import annotations

import random

from alignkit import scored, sn, sp

from backend.app.contracts.models import AlignedEvent, Evidence
from backend.app.pipeline.alignment.align import Grouping, Scored, group, match
from backend.app.pipeline.alignment.evidence import build_events, build_evidence
from backend.app.pipeline.alignment.score import Seen, Speech

MIN = 0.35


def pairs_of(matched: list[Scored]) -> set[tuple[str, str]]:
    return {(p.u.id, p.o.id) for p in matched}


def events_of(
    speech: list[Speech], seen: list[Seen], pairs: list[Scored], pad: float = 3.0
) -> Grouping:
    return group(speech, seen, pairs, match(pairs, MIN), pad, MIN)


def shape(g: Grouping) -> list[tuple[list[str], list[str]]]:
    return [(sorted(e.utterance_ids), sorted(e.observation_ids)) for e in g.events]


# --- matching
# --------------------------------------------------------------------------------------


def test_a_pair_below_the_minimum_is_not_matched_and_the_minimum_itself_is() -> None:
    u, o = sp("u-1", 0, 1), sn("v-1", 0)
    assert match([scored(u, o, 0.349999)], MIN) == []
    assert [p.score for p in match([scored(u, o, 0.35)], MIN)] == [0.35]


def test_assignment_is_the_best_total_not_the_greedy_best_pair() -> None:
    u1, u2, o1, o2 = sp("u-1", 0, 1), sp("u-2", 0, 1), sn("v-1", 0), sn("v-2", 0)
    pairs = [scored(u1, o1, 0.9), scored(u1, o2, 0.8), scored(u2, o1, 0.85), scored(u2, o2, 0.0)]
    assert pairs_of(match(pairs, MIN)) == {
        ("u-1", "v-2"),
        ("u-2", "v-1"),
    }  # 0.8 + 0.85 beats 0.9 + 0.0


def test_pairs_below_the_minimum_cannot_push_out_a_valid_pair() -> None:
    u1, u2, o1, o2 = sp("u-1", 0, 1), sp("u-2", 0, 1), sn("v-1", 0), sn("v-2", 0)
    pairs = [
        scored(u1, o1, 0.36),
        scored(u1, o2, 0.2),
        scored(u2, o1, 0.33),
    ]  # 0.2 + 0.33 is the larger total
    assert pairs_of(match(pairs, MIN)) == {("u-1", "v-1")}


def test_an_ingredient_is_matched_before_a_utensil_even_when_the_other_total_is_higher() -> None:
    add, heat = sp("u-1", 18.2, 19.6, lexicon=["ghee"]), sp("u-2", 21.0, 24.8, lexicon=["ghee"])
    spoon, ghee = (
        sn("v-1", 18.5, kind="utensil"),
        sn("v-2", 18.5, 19.0, kind="ingredient", lexicon="ghee"),
    )
    pairs = [scored(add, spoon, 0.444), scored(add, ghee, 0.586), scored(heat, ghee, 0.392)]
    assert pairs_of(match(pairs, MIN)) == {("u-1", "v-2")}
    g = events_of([add, heat], [spoon, ghee], pairs)
    assert shape(g) == [(["u-1"], ["v-1", "v-2"]), (["u-2"], [])]


def test_a_texture_is_matched_when_its_utterance_is_still_free() -> None:
    u, o = sp("u-1", 55.0, 58.6), sn("v-1", 56.5, kind="texture")
    assert pairs_of(match([scored(u, o, 0.5)], MIN)) == {("u-1", "v-1")}


def test_one_observation_goes_to_one_utterance_and_separate_blocks_do_not_interact() -> None:
    o = sn("v-1", 0)
    same = [scored(sp("u-1", 0, 1), o, 0.7), scored(sp("u-2", 0, 1), o, 0.6)]
    far = [scored(sp("u-3", 50, 51), sn("v-2", 50), 0.4)]
    assert pairs_of(match(same + far, MIN)) == {("u-1", "v-1"), ("u-3", "v-2")}


# --- events
# ----------------------------------------------------------------------------------------


def test_a_matched_pair_is_one_event_spanning_both() -> None:
    u, o = sp("u-1", 5.1, 8.3), sn("v-1", 6.0, 9.0)
    [e] = events_of([u], [o], [scored(u, o, 0.8)]).events
    assert (e.start_s, e.end_s, e.utterance_ids, e.observation_ids, e.scores) == (
        5.1,
        9.0,
        {"u-1"},
        {"v-1"},
        [0.8],
    )


def test_an_unmatched_action_or_ingredient_is_a_visual_only_event_and_a_lone_utensil_is_not() -> (
    None
):
    seen = [
        sn("v-1", 71.0, 73.0, kind="action"),
        sn("v-2", 90.0, kind="ingredient"),
        sn("v-3", 120.0, kind="utensil"),
    ]
    g = events_of([], seen, [])
    assert shape(g) == [([], ["v-1"]), ([], ["v-2"])] and g.observations_without_event == ["v-3"]


def test_milk_poured_silently_while_the_cook_talks_about_sugar_stays_visual_only() -> None:
    u = sp("u-1", 10.0, 14.0, lexicon=["sugar"])
    sugar, milk = sn("v-1", 11.0, 12.0, lexicon="sugar"), sn("v-2", 12.0, 13.0, lexicon="milk")
    g = events_of([u], [sugar, milk], [scored(u, sugar, 0.8), scored(u, milk, 0.45)])
    assert shape(g) == [(["u-1"], ["v-1"]), ([], ["v-2"])]


def test_a_second_observation_of_the_ingredient_the_cook_named_joins_the_pair() -> None:
    u = sp("u-1", 10.0, 12.0, lexicon=["ghee"])
    ghee = sn("v-1", 10.5, kind="ingredient", lexicon="ghee")
    add = sn("v-2", 10.5, 13.0, kind="action", lexicon="ghee")
    g = events_of([u], [ghee, add], [scored(u, ghee, 0.7), scored(u, add, 0.6)])
    assert shape(g) == [(["u-1"], ["v-1", "v-2"])] and g.companions == ["v-2"]
    assert g.events[0].end_s == 13.0 and g.events[0].scores == [0.7]
    weak = events_of([u], [ghee, add], [scored(u, ghee, 0.7), scored(u, add, 0.34)])
    assert shape(weak) == [(["u-1"], ["v-1"]), ([], ["v-2"])] and weak.companions == []


def test_visual_only_events_that_share_a_moment_are_one() -> None:
    seen = [
        sn("v-1", 71.0, 73.0, kind="action"),
        sn("v-2", 73.0, kind="ingredient"),
        sn("v-3", 73.5, kind="action"),
    ]
    assert shape(events_of([], seen, [])) == [([], ["v-1", "v-2"]), ([], ["v-3"])]


def test_an_unmatched_utterance_is_a_spoken_event_only_when_it_has_cooking_content() -> None:
    g = events_of([sp("u-1", 0, 2), sp("u-2", 10, 12, content=False)], [], [])
    assert shape(g) == [(["u-1"], [])] and g.utterances_without_event == ["u-2"]


def test_a_matched_utterance_without_content_is_still_in_its_event() -> None:
    u, o = sp("u-1", 0, 2, content=False), sn("v-1", 0, 2)
    g = events_of([u], [o], [scored(u, o, 0.6)])
    assert shape(g) == [(["u-1"], ["v-1"])] and g.utterances_without_event == []


def test_a_second_sentence_over_the_same_action_joins_it_but_one_that_only_touches_does_not() -> (
    None
):
    first, second, third = sp("u-1", 30.2, 34.0), sp("u-2", 40.5, 44.0), sp("u-3", 41.0, 46.0)
    stir = sn("v-1", 30.0, 41.0)
    g = events_of([first, second, third], [stir], [scored(first, stir, 0.8)])
    assert [(e.start_s, e.end_s) for e in g.events] == [(30.0, 44.0), (41.0, 46.0)]
    assert shape(g) == [(["u-1", "u-2"], ["v-1"]), (["u-3"], [])]


def test_two_matched_pairs_that_overlap_stay_two_events() -> None:
    u1, u2, o1, o2 = sp("u-1", 0, 5), sp("u-2", 4, 9), sn("v-1", 0, 5), sn("v-2", 4, 9)
    g = events_of([u1, u2], [o1, o2], [scored(u1, o1, 0.9), scored(u2, o2, 0.6)])
    assert shape(g) == [(["u-1"], ["v-1"]), (["u-2"], ["v-2"])]


def test_context_joins_the_event_it_overlaps_most_else_the_nearest_within_the_pad() -> None:
    u1, u2 = sp("u-1", 0, 10), sp("u-2", 9, 20)
    o1, o2 = sn("v-1", 0, 10), sn("v-2", 9, 20)
    pairs = [scored(u1, o1, 0.9), scored(u2, o2, 0.9)]
    texture, near, far = (
        sn("v-3", 8, 14, kind="texture"),
        sn("v-4", 22.5, kind="color"),
        sn("v-5", 23.5, kind="color"),
    )
    g = events_of([u1, u2], [o1, o2, texture, near, far], pairs)
    assert shape(g) == [(["u-1"], ["v-1"]), (["u-2"], ["v-2", "v-3", "v-4"])]
    assert g.observations_without_event == ["v-5"]


def test_a_utensil_near_a_spoken_only_event_does_not_make_it_a_visual_one() -> None:
    g = events_of([sp("u-1", 0, 2)], [sn("v-1", 3.0, kind="utensil")], [])
    assert shape(g) == [(["u-1"], [])] and g.observations_without_event == ["v-1"]


def random_case(seed: int) -> tuple[list[Speech], list[Seen], list[Scored]]:
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not security
    foods = ["ghee", "milk", "sugar"]
    speech, t = [], 0.0
    for i in range(rng.randrange(0, 8)):
        t += rng.uniform(0, 5)
        end = t + rng.uniform(0.5, 5)
        speech.append(
            sp(
                f"u-{i}",
                t,
                end,
                content=rng.random() < 0.8,
                lexicon=rng.sample(foods, rng.randrange(0, 3)),
            )
        )
        t = end
    seen = []
    for i in range(rng.randrange(0, 12)):
        start = rng.uniform(0, 50)
        seen.append(
            sn(
                f"v-{i}",
                start,
                start + rng.choice([0.0, 0.0, 2.0, 12.0]),
                lexicon=rng.choice([None, *foods]),
                kind=rng.choice(["action", "ingredient", "utensil", "texture"]),
            )
        )
    pairs = [
        scored(u, o, round(rng.random(), 2))
        for u in speech
        for o in seen
        if max(u.start_s - o.end_s, o.start_s - u.end_s) <= 3.0
    ]
    return speech, seen, pairs


def test_invariants_hold_on_random_input_and_the_order_of_the_input_does_not_matter() -> None:
    for seed in range(300):
        speech, seen, pairs = random_case(seed)
        g = events_of(speech, seen, pairs)
        matched = match(pairs, MIN)
        in_u = [i for e in g.events for i in e.utterance_ids]
        in_o = [i for e in g.events for i in e.observation_ids]
        assert sorted(in_u + g.utterances_without_event) == sorted(u.id for u in speech), seed
        assert sorted(in_o + g.observations_without_event) == sorted(o.id for o in seen), seed
        assert all(
            o.kind not in ("action", "ingredient")
            for o in seen
            if o.id in g.observations_without_event
        ), seed
        assert sum(len(e.scores) for e in g.events) == len(matched), seed
        for e in g.events:  # said and shown together only through a matched pair
            assert (
                bool(e.utterance_ids and e.observation_ids) == bool(e.scores) and len(e.scores) <= 1
            ), seed
        assert [e.start_s for e in g.events] == sorted(e.start_s for e in g.events), seed
        for items in (speech, seen, pairs):
            random.Random(seed).shuffle(items)  # type: ignore[arg-type]  # noqa: S311 - seeded test data, not security
        assert shape(events_of(speech, seen, pairs)) == shape(g), seed


# --- evidence and aligned events
# -------------------------------------------------------------------


def build(
    speech: list[Speech], seen: list[Seen], pairs: list[Scored]
) -> tuple[list[Evidence], list[AlignedEvent]]:
    g = events_of(speech, seen, pairs)
    evidence, by_u, by_f, by_o = build_evidence(speech, seen, g.events)
    return evidence, build_events(g.events, speech, seen, by_u, by_f, by_o)


def test_evidence_is_numbered_speech_then_frames_then_observations_each_in_time_order() -> None:
    u1, u2 = sp("u-1", 18.2, 19.6), sp("u-2", 5.1, 8.3)
    o1, o2 = (
        sn("v-1", 6.0, 9.0, kind="action", frame_t=7.5),
        sn("v-2", 18.5, 19.0, kind="ingredient"),
    )
    evidence, events = build([u1, u2], [o1, o2], [scored(u1, o2, 0.7), scored(u2, o1, 0.8)])
    assert [(e.id, e.utterance_id or e.frame_id or e.observation_id) for e in evidence] == [
        ("e-0001", "u-2"),
        ("e-0002", "u-1"),
        ("e-0003", "f-007500"),
        ("e-0004", "f-018500"),
        ("e-0005", "v-1"),
        ("e-0006", "v-2"),
    ]
    assert [(e.id, e.evidence_ids, e.alignment_score) for e in events] == [
        ("ev-0001", ["e-0001", "e-0003", "e-0005"], 0.8),
        ("ev-0002", ["e-0002", "e-0004", "e-0006"], 0.7),
    ]


def test_evidence_copies_the_text_and_the_times_from_its_source() -> None:
    u, o = sp("u-1", 18.2, 19.6, text="थोड़ा सा घी"), sn("v-1", 18.5, 19.0, frame_t=18.5)
    (said, frame, seen), _ = build([u], [o], [scored(u, o, 0.9)])
    assert (
        said.kind,
        said.start_s,
        said.end_s,
        said.text_original,
        said.confidence,
        said.provenance,
    ) == ("speech", 18.2, 19.6, "थोड़ा सा घी", 0.9, "spoken")
    assert (frame.kind, frame.start_s, frame.end_s, frame.confidence, frame.provenance) == (
        "frame",
        18.5,
        18.5,
        None,
        "visual",
    )
    assert (seen.kind, seen.start_s, seen.end_s, seen.observation, seen.provenance) == (
        "visual_observation",
        18.5,
        19.0,
        "v-1 description",
        "visual",
    )
    for e in (said, frame, seen):
        assert sum(x is not None for x in (e.utterance_id, e.frame_id, e.observation_id)) == 1


def test_provenance_of_an_event_is_spoken_visual_or_both() -> None:
    u1, u2 = sp("u-1", 0, 2), sp("u-2", 10, 12)
    o1, o2 = sn("v-1", 0, 2), sn("v-2", 30, 32)
    _, events = build([u1, u2], [o1, o2], [scored(u1, o1, 0.9)])
    assert [(e.provenance, e.alignment_score) for e in events] == [
        ("spoken_and_visual", 0.9),
        ("spoken", 0.0),
        ("visual", 0.0),
    ]


def test_an_observation_without_an_event_still_gets_evidence_and_small_talk_does_not() -> None:
    evidence, events = build(
        [sp("u-2", 50, 52, content=False)], [sn("v-2", 100.0, kind="texture")], []
    )
    assert events == [] and [(e.kind, e.observation_id or e.frame_id) for e in evidence] == [
        ("frame", "f-100000"),
        ("visual_observation", "v-2"),
    ]


def test_two_observations_of_one_frame_share_its_evidence() -> None:
    evidence, _ = build([], [sn("v-1", 18.5), sn("v-2", 18.5, kind="ingredient")], [])
    assert [e.kind for e in evidence] == ["frame", "visual_observation", "visual_observation"]
