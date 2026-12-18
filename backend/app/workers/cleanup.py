"""Cancellation cleanup. Owner: M4. Originals (source/) stay until DELETE (ARCHITECTURE §8)."""

from __future__ import annotations

from typing import Protocol

DERIVED_PREFIXES = ("media/", "transcribe/", "frames/", "artifacts/", "exports/")


class _Deleter(Protocol):
    def delete_prefix(self, prefix: str) -> int: ...


def delete_derived(store: _Deleter, job_id: str) -> int:
    """Delete every derived object of a job; keep jobs/{id}/source/. Returns objects deleted."""
    return sum(store.delete_prefix(f"jobs/{job_id}/{p}") for p in DERIVED_PREFIXES)
