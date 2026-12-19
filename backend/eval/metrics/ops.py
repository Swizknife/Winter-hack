"""Latency, calls and cost from ``metrics.json``. The cost is None until a run reports its
tokens."""

from __future__ import annotations

from backend.eval.cost import total_usd
from backend.eval.metrics.common import Json

CALLS = (
    "calls",
    "calls_describe",
    "calls_classify",
    "calls_self_consistency",
    "calls_schema_retry",
    "calls_escalation",
)


def ops_metrics(metrics: Json) -> Json:
    stages = metrics.get("stages", {}).values()
    return {
        "latency_s": float(sum(s.get("latency_s", 0.0) for s in stages)),
        "model_calls": float(sum(s.get(n, 0.0) for s in stages for n in CALLS)),
        "cost_usd": total_usd(metrics),
    }
