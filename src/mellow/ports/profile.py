"""Injected boundaries for Owner profile projections."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from mellow.memory.errors import MemoryFailure
from mellow.memory.types import ProfileProjection
from mellow.shared.types import Result


class ProfileProjectionStore(Protocol):
    """Durable store for the current projection of each profile field."""

    def list_projections(self) -> Result[list[ProfileProjection], MemoryFailure]: ...

    def replace_projections(
        self, projections: Iterable[ProfileProjection]
    ) -> Result[None, MemoryFailure]: ...

    def replace_projections_in_transaction(
        self, transaction: object, projections: Iterable[ProfileProjection]
    ) -> None: ...


__all__ = ["ProfileProjectionStore"]
