"""FastAPI application factory. Owner: M2.

Docker starts `uvicorn backend.app.main:app`. The module-level `app` is built lazily on first
access, so importing `create_app` (tests, OpenAPI export) never needs a complete environment.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from backend.app.api.errors import install_error_handlers
from backend.app.api.middleware import (
    BodyLimitMiddleware,
    OriginCheckMiddleware,
    RequestContextMiddleware,
)
from backend.app.api.routers import health, jobs, recipes, sessions
from backend.app.core.logging import configure_logging
from backend.app.core.settings import Env, Settings, get_settings

API_PREFIX = "/api/v1"
API_VERSION = "0.1.0"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    docs = settings.env is Env.DEV
    app = FastAPI(
        title="ANDAAZ SE API",
        version=API_VERSION,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings

    install_error_handlers(app)
    # Last added is outermost: request ID wraps everything, then body limit, then origin check.
    app.add_middleware(OriginCheckMiddleware, app_origin=settings.app_origin)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(RequestContextMiddleware)

    app.include_router(health.router)
    app.include_router(sessions.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)
    app.include_router(recipes.router, prefix=API_PREFIX)
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    global _app
    if name == "app":
        if _app is None:
            settings = get_settings()
            configure_logging(settings.log_level)
            _app = create_app(settings)
        return _app
    raise AttributeError(name)
