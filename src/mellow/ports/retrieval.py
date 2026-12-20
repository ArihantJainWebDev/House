"""Injected retrieval, embedding, and vector-index contracts."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, TypeAlias

from mellow.memory.types import (
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
)

Vector: TypeAlias = tuple[float, ...]
RetrievalQuery: TypeAlias = MemoryQuery


@dataclass(frozen=True, slots=True)
class CandidateMetadata:
    """Deterministic, content-free metadata carried by retrieval candidates.

    Candidate metadata is deliberately separate from indexed text and vector
    values.  It contains only the identifiers and ranking/filtering fields
    needed by later retrieval stages, never a prompt, document body, or model
    response.
    """

    record_id: RecordId
    version_id: MemoryVersionId
    source_id: SourceId
    subject_key: str
    record_kind: str
    topic_key: str | None
    sensitivity: SensitivityClass
    lifecycle: LifecycleState
    forgotten: bool
    created_at: datetime
    token_count: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.record_id, RecordId):
            raise TypeError("record_id must be a RecordId")
        if not isinstance(self.version_id, MemoryVersionId):
            raise TypeError("version_id must be a MemoryVersionId")
        if not isinstance(self.source_id, SourceId):
            raise TypeError("source_id must be a SourceId")
        if not isinstance(self.subject_key, str) or not self.subject_key.strip():
            raise ValueError("subject_key is required")
        if not isinstance(self.record_kind, str) or not self.record_kind.strip():
            raise ValueError("record_kind is required")
        if self.topic_key is not None and (
            not isinstance(self.topic_key, str) or not self.topic_key.strip()
        ):
            raise ValueError("topic_key must be non-empty when provided")
        if not isinstance(self.sensitivity, SensitivityClass):
            raise TypeError("sensitivity must be a SensitivityClass")
        if not isinstance(self.lifecycle, LifecycleState):
            raise TypeError("lifecycle must be a LifecycleState")
        if not isinstance(self.forgotten, bool):
            raise TypeError("forgotten must be a bool")
        if not isinstance(self.created_at, datetime) or self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        if not isinstance(self.token_count, int) or isinstance(self.token_count, bool) or self.token_count < 0:
            raise ValueError("token_count must be a non-negative integer")
        object.__setattr__(self, "subject_key", self.subject_key.strip().casefold())
        object.__setattr__(self, "record_kind", self.record_kind.strip().casefold())
        if self.topic_key is not None:
            object.__setattr__(self, "topic_key", self.topic_key.strip().casefold())

    @classmethod
    def from_hit(
        cls,
        hit: MemoryHit,
        *,
        topic_key: str | None = None,
        forgotten: bool | None = None,
    ) -> "CandidateMetadata":
        """Build stable candidate metadata from a canonical memory hit."""

        return cls(
            hit.record_id,
            hit.version_id,
            hit.source_id,
            hit.subject_key,
            hit.record_kind,
            topic_key,
            hit.sensitivity,
            hit.lifecycle,
            hit.lifecycle is LifecycleState.FORGOTTEN if forgotten is None else forgotten,
            hit.created_at,
            hit.token_count,
        )


@dataclass(frozen=True, slots=True)
class FullTextItem:
    """One normalized local full-text document and its safe metadata."""

    metadata: CandidateMetadata
    normalized_text: str

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, CandidateMetadata):
            raise TypeError("metadata must be CandidateMetadata")
        if not isinstance(self.normalized_text, str):
            raise TypeError("normalized_text must be a string")


@dataclass(frozen=True, slots=True)
class FullTextHit:
    """A full-text candidate before hybrid ranking."""

    metadata: CandidateMetadata
    score: float

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, CandidateMetadata):
            raise TypeError("metadata must be CandidateMetadata")
        if not isinstance(self.score, (int, float)) or not math.isfinite(self.score) or self.score < 0:
            raise ValueError("score must be a finite non-negative number")


@dataclass(frozen=True, slots=True)
class VectorItem:
    """One record embedding supplied to a vector index."""

    record_id: RecordId
    vector: Vector
    metadata: CandidateMetadata | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.record_id, RecordId):
            raise TypeError("record_id must be a RecordId")
        if not isinstance(self.vector, tuple) or not self.vector:
            raise ValueError("vector must be a non-empty tuple")
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in self.vector):
            raise ValueError("vector values must be finite numbers")
        if self.metadata is not None and not isinstance(self.metadata, CandidateMetadata):
            raise TypeError("metadata must be CandidateMetadata")


@dataclass(frozen=True, slots=True)
class IndexFilter:
    """Metadata-only filtering requested from a vector index."""

    include_forgotten: bool = False
    topic_key: str | None = None
    direct_question: bool = False
    sensitivity: SensitivityClass | None = None


@dataclass(frozen=True, slots=True)
class Hit:
    """A vector candidate before retrieval-service ranking."""

    record_id: RecordId
    score: float
    metadata: CandidateMetadata | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.record_id, RecordId):
            raise TypeError("record_id must be a RecordId")
        if not isinstance(self.score, (int, float)) or not math.isfinite(self.score):
            raise ValueError("score must be a finite number")
        if self.metadata is not None and not isinstance(self.metadata, CandidateMetadata):
            raise TypeError("metadata must be CandidateMetadata")


class FullTextIndex(Protocol):
    """Local normalized full-text candidate index."""

    def upsert(self, items: list[FullTextItem]) -> None: ...

    def delete(self, ids: list[RecordId]) -> None: ...

    def search(self, query: str, k: int, filter: IndexFilter) -> list[FullTextHit]: ...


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


__all__ = [
    "CandidateMetadata",
    "Embedder",
    "FullTextHit",
    "FullTextIndex",
    "FullTextItem",
    "Hit",
    "IndexFilter",
    "RetrievalQuery",
    "RetrievalService",
    "Vector",
    "VectorIndex",
    "VectorItem",
]
