"""The part of M2's ``JobRepository`` (INTEGRATION_CONTRACT §8.1) that ``validate`` uses."""

from __future__ import annotations

from typing import Protocol

from backend.app.contracts.models import Recipe


class RecipeRepository(Protocol):
    def put_recipe_version(self, recipe: Recipe, expected_current: int | None) -> None: ...
    def get_recipe(self, job_id: str, version: int | None = None) -> Recipe | None: ...
