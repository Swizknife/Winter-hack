"""Print the API's OpenAPI document (`> contracts/openapi.json`). Owner: M2.

Deterministic (sorted keys, fixed settings, no environment or AWS needed), so CI can diff it
against the committed file. Usage: `python -m backend.scripts.export_openapi`.
"""

from __future__ import annotations

import json
import sys

from backend.app.core.settings import Settings
from backend.app.main import create_app


def openapi_document() -> str:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, pipeline_mode="fixture", queue_mode="local"
    )
    doc = create_app(settings).openapi()
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    sys.stdout.write(openapi_document())


if __name__ == "__main__":
    main()
