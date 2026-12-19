"""MemoryRecipes: the recipe part of M2's ``JobRepository``, in memory, with its version check."""

from __future__ import annotations

from backend.app.contracts.models import Recipe


class VersionConflict(Exception):
    """Another version is already current (M2 raises its own error for this)."""


class MemoryRecipes:
    def __init__(self) -> None:
        self.recipes: dict[str, list[Recipe]] = {}

    def put_recipe_version(self, recipe: Recipe, expected_current: int | None) -> None:
        stored = self.recipes.setdefault(recipe.job_id, [])
        if (stored[-1].version if stored else None) != expected_current:
            raise VersionConflict(recipe.job_id)
        stored.append(recipe.model_copy(deep=True))

    def get_recipe(self, job_id: str, version: int | None = None) -> Recipe | None:
        stored = self.recipes.get(job_id, [])
        if version is None:
            return stored[-1] if stored else None
        return next((r for r in stored if r.version == version), None)
