"""The ``TextModel`` port (INTEGRATION_CONTRACT §8.1). Replaced by the Protocol in M2's contracts/ports.py when
it exists. The real implementation (agents/models.py: Strands, Mantle or Converse) waits for the G1 model spike."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel


class ModelRefused(Exception):
    """The model declined to answer (``stop_reason: "refusal"``). An adapter raises this instead of returning."""


class TextModel(Protocol):
    def structured(self, *, role: str, system: str, user: str, schema: type[BaseModel], effort: str) -> BaseModel: ...
