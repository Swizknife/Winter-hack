"""Shared FastAPI dependencies. Owner: M2."""

from __future__ import annotations

from fastapi import Request

from backend.app.core.settings import Settings


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings
