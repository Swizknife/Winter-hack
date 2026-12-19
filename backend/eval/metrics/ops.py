"""Latency, calls, tokens and cost from ``metrics.json``. Cost is None until a run reports its
tokens."""

from __future__ import annotations

from backend.eval.metrics.common import Json

# docs/COST_MODEL.md, USD per 1M tokens (US regional endpoint; marked "verify" there).
USD_PER_M_IN, USD_PER_M_OUT = 4.40, 22.00


def ops_metrics(metrics: Json) -> Json:
    stages = metrics.get("stages", {})

    def total(*names: str) -> float:
        return float(sum(s.get(n, 0.0) for s in stages.values() for n in names))

    tokens = any("tokens_in" in s for s in stages.values())
    usd = total("tokens_in") * USD_PER_M_IN + total("tokens_out") * USD_PER_M_OUT
    return {
        "latency_s": total("latency_s"),
        "model_calls": total(
            "calls",
            "calls_describe",
            "calls_classify",
            "calls_self_consistency",
            "calls_schema_retry",
        ),
        "cost_usd": usd / 1e6 if tokens else None,
    }
