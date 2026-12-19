"""S3 keys of one job (INTEGRATION_CONTRACT §9). Every stage builds its keys here; none is ever a URL."""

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
