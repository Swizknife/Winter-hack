"""The ``TextModel`` port (contracts/ports.py), and the refusal M3 adds to it.

The real implementation (agents/models.py: Strands, Mantle or Converse) waits for the G1 spike.
"""

from __future__ import annotations

from backend.app.contracts.ports import TextModel

__all__ = ["ModelRefused", "TextModel"]


class ModelRefused(Exception):
    """The model declined to answer (``stop_reason: "refusal"``). Adapters raise it."""
