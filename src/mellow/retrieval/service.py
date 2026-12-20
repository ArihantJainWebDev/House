"""State-backed retrieval filters used by the M02 context boundary."""

from __future__ import annotations

from mellow.memory.types import LifecycleState, MemoryHit, MemoryQuery, SensitivityClass
from mellow.ports.memory import MemoryStore
from mellow.ports.retrieval import RetrievalService
from mellow.shared.types import Err


class MemoryRetrievalService:
    """Retrieve only records eligible for the model context.

    The canonical store owns forgotten and topic-state filtering.  This
    boundary repeats the forgotten check and applies the final sensitivity
    rule so a direct-topic query cannot turn either control into a prompt
    bypass.  Sensitive records remain available to Owner controls and local
    processing, but are never placed in a normal model request.
    """

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def retrieve(self, query: MemoryQuery) -> list[MemoryHit]:
        result = self._store.query(query)
        if isinstance(result, Err):
            return []
        return [
            hit
            for hit in result.value
            if hit.lifecycle is not LifecycleState.FORGOTTEN
            and hit.sensitivity is SensitivityClass.NORMAL
        ]


StoreRetrievalService = MemoryRetrievalService

__all__ = ["MemoryRetrievalService", "StoreRetrievalService"]
