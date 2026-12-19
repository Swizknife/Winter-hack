"""Tokens used by model calls, for the stage metrics, ``metrics.json`` and the cost of a job
(docs/COST_MODEL.md). Numbers only."""

from __future__ import annotations

import threading
from dataclasses import dataclass

ESCALATION = "_escalation"  # the end of a role's name when the escalation model answers it


@dataclass(frozen=True)
class Usage:
    """One call, or the sum of several. ``tokens_in`` leaves out what came from the prompt cache."""

    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    calls: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.tokens_in + other.tokens_in,
            self.tokens_out + other.tokens_out,
            self.cache_read + other.cache_read,
            self.cache_write + other.cache_write,
            self.calls + other.calls,
        )


class UsageMeter:
    """What the calls of one job used, by role, since it was last emptied. Thread-safe: vision
    windows run concurrently. The tokens of a failed attempt stay in it and are reported with the
    next stage that succeeds, because they were paid for too."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._roles: dict[str, Usage] = {}

    def add(self, role: str, usage: Usage) -> None:
        with self._lock:
            self._roles[role] = self._roles.get(role, Usage()) + usage

    def read(self) -> dict[str, Usage]:
        with self._lock:
            return dict(self._roles)

    def empty(self) -> dict[str, Usage]:
        """What ``read`` returns, and start again from zero."""
        with self._lock:
            roles, self._roles = self._roles, {}
            return roles


def usage_metrics(roles: dict[str, Usage]) -> dict[str, float]:
    """``tokens_in``, ``tokens_out``, ``tokens_cache_read`` and ``tokens_cache_write``; the
    escalation model's are kept apart (``escalation_…``) because its price differs. Empty when no
    model was called, so that a replay does not look like a run that cost nothing."""
    out: dict[str, float] = {}
    for prefix, escalated in (("", False), ("escalation_", True)):
        used = [u for role, u in roles.items() if role.endswith(ESCALATION) is escalated]
        if used:
            total = sum(used, Usage())
            out |= {
                f"{prefix}tokens_in": float(total.tokens_in),
                f"{prefix}tokens_out": float(total.tokens_out),
                f"{prefix}tokens_cache_read": float(total.cache_read),
                f"{prefix}tokens_cache_write": float(total.cache_write),
            }
    return out
