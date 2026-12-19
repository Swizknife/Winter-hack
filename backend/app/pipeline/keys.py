"""S3 keys of one job (INTEGRATION_CONTRACT §9). Every stage builds its keys here; none is ever a
URL."""

from __future__ import annotations

SOURCE_EXTENSIONS = {"video/mp4": "mp4", "video/quicktime": "mov"}


def source_key(job_id: str, content_type: str) -> str:
    return f"jobs/{job_id}/source/original.{SOURCE_EXTENSIONS[content_type]}"


def normalized_key(job_id: str) -> str:
    return f"jobs/{job_id}/media/normalized.mp4"


def audio_key(job_id: str) -> str:
    return f"jobs/{job_id}/media/audio.flac"


def transcribe_prefix(job_id: str) -> str:
    return f"jobs/{job_id}/transcribe/"


def frame_key(job_id: str, frame_id: str) -> str:
    return f"jobs/{job_id}/frames/{frame_id}.jpg"


def artifact_key(job_id: str, name: str) -> str:
    return f"jobs/{job_id}/artifacts/{name}"


def transcript_key(job_id: str) -> str:
    return artifact_key(job_id, "transcript.json")


def frames_key(job_id: str) -> str:
    """The final, capped ``Frame[]`` the later stages read (written by frames_dense)."""
    return artifact_key(job_id, "frames.json")


def frames_coarse_key(job_id: str) -> str:
    """M3-internal: frames_coarse's filtered candidates, with pHashes for frames_dense's dedupe."""
    return artifact_key(job_id, "frames_coarse.json")


def observations_key(job_id: str) -> str:
    """``VisualObservation[]`` (INTEGRATION_CONTRACT §9). Written last, so its existence means the
    stage finished."""
    return artifact_key(job_id, "observations.json")


def vision_windows_key(job_id: str) -> str:
    """M3-internal: what happened to each vision window (not analyzed, no visual evidence,
    ambiguous), and the per-window extras (actions, textures, colors, visible labels) that are not
    part of ``VisualObservation``."""
    return artifact_key(job_id, "vision_windows.json")


def embeddings_key(job_id: str) -> str:
    """The per-job embedding cache (AI_PIPELINE §2.7), so a retry does not pay for the same vectors
    twice."""
    return artifact_key(job_id, "embeddings.npz")


def alignment_key(job_id: str) -> str:
    return artifact_key(job_id, "alignment.json")


def evidence_bundle_key(job_id: str) -> str:
    """The ``EvidenceBundle`` (INTEGRATION_CONTRACT §5.3). Written last, so its existence means
    ``align`` finished."""
    return artifact_key(job_id, "evidence_bundle.json")


def recipe_draft_key(job_id: str) -> str:
    return artifact_key(job_id, "recipe_draft.json")


def validation_key(job_id: str) -> str:
    """Claims, verdicts, issues and the finished Recipe v1. Stored before the repository gets it, so
    a
    retry never pays twice."""
    return artifact_key(job_id, "validation.json")


def model_answer_key(job_id: str, digest: str) -> str:
    """M3-internal: one answer of a model, stored as soon as it arrives (pipeline/answers.py)."""
    return artifact_key(job_id, f"model_answers/{digest}.json")


def metrics_key(job_id: str) -> str:
    """Counts, calls and latency only (INTEGRATION_CONTRACT §9: "no content")."""
    return artifact_key(job_id, "metrics.json")
