"""What a recipe references in the evidence bundle (used by GET /media and GET /recipe). Owner: M2.

Keys come from M3's `pipeline/keys.py` (INTEGRATION_CONTRACT §9), a dependency-free module.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from backend.app.contracts.models import EvidenceBundle, Recipe
from backend.app.contracts.ports import ObjectStore
from backend.app.pipeline.keys import evidence_bundle_key


def referenced_evidence_ids(recipe: Recipe) -> set[str]:
    ids: set[str] = set()
    for ing in recipe.ingredients:
        ids.update(ing.evidence_ids)
        ids.update(ing.quantity.evidence_ids)
    for step in recipe.steps:
        ids.update(step.evidence_ids)
        for cp in step.visual_checkpoints:
            ids.update(cp.evidence_ids)
    for clar in recipe.clarifications:
        ids.update(clar.evidence_ids)
    return ids


def load_bundle(store: ObjectStore, job_id: str) -> EvidenceBundle | None:
    try:
        data = store.get_json(evidence_bundle_key(job_id))
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404", "NotFound"}:
            return None
        raise
    return EvidenceBundle.model_validate(data)


def referenced_frame_keys(recipe: Recipe, bundle: EvidenceBundle, cap: int) -> dict[str, str]:
    """frameId -> S3 key for frames the recipe shows: checkpoint frames first, then frames
    behind referenced evidence (directly, or through a visual observation). At most `cap`."""
    by_id = {f.id: f.s3_key for f in bundle.frames}
    observations = {o.id: o.frame_ids for o in bundle.observations}
    wanted = referenced_evidence_ids(recipe)
    ordered: list[str] = [cp.frame_id for s in recipe.steps for cp in s.visual_checkpoints]
    for ev in bundle.evidence:
        if ev.id not in wanted:
            continue
        if ev.frame_id:
            ordered.append(ev.frame_id)
        if ev.observation_id:
            ordered.extend(observations.get(ev.observation_id, []))
    out: dict[str, str] = {}
    for fid in ordered:
        if fid in by_id and fid not in out:
            out[fid] = by_id[fid]
            if len(out) >= cap:
                break
    return out
