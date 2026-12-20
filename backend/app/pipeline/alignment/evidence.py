"""Evidence IDs and the ``EvidenceBundle`` (docs/AI_PIPELINE.md §2.7; INTEGRATION_CONTRACT §5.3,
§2).

``e-0001…`` are numbered in three runs, each in time order: the utterances that are in an event,
then the sharpest frame of each observation, then the observations. Every observation gets evidence,
even one no event could take, because a recipe may still cite it (a visual checkpoint such as
"glossy"). IDs are made here, by code; models only cite them. Evidence keeps its own provenance (an
observation is always ``visual``), whatever the event it is in.
"""

from __future__ import annotations

from collections.abc import Sequence

from backend.app.contracts.enums import Provenance
from backend.app.contracts.models import AlignedEvent, Evidence
from backend.app.pipeline.alignment.align import RawEvent
from backend.app.pipeline.alignment.score import Seen, Speech


def _r(t: float) -> float:
    return round(t, 3)


def build_evidence(
    speech: Sequence[Speech], seen: Sequence[Seen], events: Sequence[RawEvent]
) -> tuple[list[Evidence], dict[str, str], dict[str, str], dict[str, str]]:
    """(evidence, utterance id → evidence id, frame id → evidence id, observation id → evidence
    id)."""
    cited = {uid for e in events for uid in e.utterance_ids}
    items: list[Evidence] = []
    by_u: dict[str, str] = {}
    by_f: dict[str, str] = {}
    by_o: dict[str, str] = {}

    def add(**kw: object) -> str:
        evidence_id = f"e-{len(items) + 1:04d}"
        items.append(Evidence.model_validate({"id": evidence_id, **kw}))
        return evidence_id

    for u in sorted((u for u in speech if u.id in cited), key=lambda u: (u.start_s, u.id)):
        by_u[u.id] = add(
            kind="speech",
            start_s=_r(u.start_s),
            end_s=_r(u.end_s),
            utterance_id=u.id,
            frame_id=None,
            observation_id=None,
            text_original=u.text_original,
            translation_en=u.translation_en,
            observation=None,
            confidence=u.confidence,
            provenance="spoken",
        )
    for o in sorted(seen, key=lambda o: (o.frame_t_s, o.frame_id)):
        if o.frame_id not in by_f:
            by_f[o.frame_id] = add(
                kind="frame",
                start_s=_r(o.frame_t_s),
                end_s=_r(o.frame_t_s),
                utterance_id=None,
                frame_id=o.frame_id,
                observation_id=None,
                text_original=None,
                translation_en=None,
                observation=None,
                confidence=None,
                provenance="visual",
            )
    for o in sorted(seen, key=lambda o: (o.start_s, o.id)):
        by_o[o.id] = add(
            kind="visual_observation",
            start_s=_r(o.start_s),
            end_s=_r(o.end_s),
            utterance_id=None,
            frame_id=None,
            observation_id=o.id,
            text_original=None,
            translation_en=None,
            observation=o.description,
            confidence=o.confidence,
            provenance="visual",
        )
    return items, by_u, by_f, by_o


def build_events(
    raw: Sequence[RawEvent],
    speech: Sequence[Speech],
    seen: Sequence[Seen],
    by_u: dict[str, str],
    by_f: dict[str, str],
    by_o: dict[str, str],
) -> list[AlignedEvent]:
    u_order = {u.id: (u.start_s, u.id) for u in speech}
    o_by_id = {o.id: o for o in seen}
    out: list[AlignedEvent] = []
    for n, e in enumerate(raw, start=1):
        uids = sorted(e.utterance_ids, key=lambda i: u_order[i])
        oids = sorted(e.observation_ids, key=lambda i: (o_by_id[i].start_s, i))
        evidence_ids = [by_u[i] for i in uids]
        for oid in oids:
            evidence_ids += [by_f[o_by_id[oid].frame_id], by_o[oid]]
        provenance = (
            Provenance.SPOKEN_AND_VISUAL
            if e.scores
            else Provenance.SPOKEN
            if uids
            else Provenance.VISUAL
        )
        out.append(
            AlignedEvent(
                id=f"ev-{n:04d}",
                start_s=_r(e.start_s),
                end_s=_r(e.end_s),
                utterance_ids=uids,
                observation_ids=oids,
                evidence_ids=sorted(set(evidence_ids)),
                provenance=provenance,
                alignment_score=round(sum(e.scores) / len(e.scores), 3) if e.scores else 0.0,
            )
        )
    return out
