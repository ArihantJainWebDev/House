"""Injected retrieval, embedding, and vector-index contracts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, TypeAlias

from mellow.memory.types import MemoryHit, MemoryQuery, RecordId

Vector: TypeAlias = tuple[float, ...]
RetrievalQuery: TypeAlias = MemoryQuery


@dataclass(frozen=True, slots=True)
class VectorItem:
    """One record embedding supplied to a vector index."""

    record_id: RecordId
    vector: Vector


@dataclass(frozen=True, slots=True)
class IndexFilter:
    """Metadata-only filtering requested from a vector index."""

    include_forgotten: bool = False
    topic_key: str | None = None
    direct_question: bool = False


@dataclass(frozen=True, slots=True)
class Hit:
    """A vector candidate before retrieval-service ranking."""

    record_id: RecordId
    score: float


class RetrievalService(Protocol):
    """Select relevant, eligible memory records for a request."""

    def retrieve(self, query: RetrievalQuery) -> list[MemoryHit]: ...


class Embedder(Protocol):
    """Local-only embedding boundary. Hosted embedding adapters are forbidden."""

    def embed(
        self, texts: list[str], purpose: Literal["query", "document"]
    ) -> list[Vector]: ...


class VectorIndex(Protocol):
    """Durable semantic-index boundary independent of a specific index library."""

    def upsert(self, items: list[VectorItem]) -> None: ...

    def delete(self, ids: list[RecordId]) -> None: ...

    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]: ...
