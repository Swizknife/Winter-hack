"""The ``TextModel`` port (contracts/ports.py), and what its adapters (agents/models.py) raise when
there is no usable answer. A wrong shape is pydantic's ``ValidationError``; errors of AWS itself
pass through for the worker's retry policy."""

from __future__ import annotations

from backend.app.contracts.ports import TextModel

__all__ = ["AnswerCutOff", "ModelRefused", "TextModel"]


class ModelRefused(Exception):
    """The model declined to answer (``stop_reason: "refusal"``). Adapters raise it."""


class AnswerCutOff(Exception):
    """The answer reached the output-token limit before it was complete. Adapters raise it, and it
    is treated like an answer that does not fit the schema: asked for once more."""
