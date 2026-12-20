"""The base of every M3 schema: camelCase on the wire like the contract, unknown fields refused."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


def wire(model: BaseModel) -> dict[str, Any]:
    """The camelCase JSON form of a model, M2's contract models included."""
    return model.model_dump(mode="json", by_alias=True)


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)

    def wire(self) -> dict[str, Any]:
        """The camelCase JSON form."""
        return wire(self)
