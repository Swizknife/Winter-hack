"""The evaluation suite (docs/EVALUATION.md). Run it with ``python -m backend.eval.run_eval``."""

import sys
from pathlib import Path

# The pipeline imports itself as ``app.pipeline``, so ``backend/`` has to be importable too.
_BACKEND = str(Path(__file__).resolve().parents[1])
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)
