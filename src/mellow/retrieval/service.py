"""Hybrid, state-aware retrieval for M02 memory context."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from mellow.memory.types import (
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    SensitivityClass,
    SourceKind,
)
from mellow.ports.memory import MemoryStore
from mellow.ports.retrieval import (
    CandidateMetadata,
    FullTextIndex,
    IndexFilter,
    VectorIndex,
)
from mellow.shared.types import Err, Ok


# The values are deliberately stable.  They are a tie-breaker, not a source of
# content relevance: explicit Owner corrections are more trustworthy than an
# extracted exchange, while system-generated records are least authoritative.
_SOURCE_CONFIDENCE = {
    SourceKind.OWNER_COMMAND: 1.0,
    SourceKind.EXCHANGE: 0.8,
    SourceKind.SYSTEM: 0.6,
}
_VERSION_PRIORITY = {
    LifecycleState.ACTIVE: 3,
    LifecycleState.PAUSED: 2,
    LifecycleState.IN_PROGRESS: 1,
    LifecycleState.SUPERSEDED: 0,
    LifecycleState.FORGOTTEN: -1,
}
_MAX_SUMMARY_CHARS = 500


@dataclass(slots=True)
class _Candidate:
    """Safe metadata and scores accumulated from both local indexes."""

    metadata: CandidateMetadata
    full_text_score: float = 0.0
    vector_score: float = 0.0
    has_full_text_score: bool = False
    has_vector_score: bool = False
    canonical: MemoryHit | None = None

    @property
    def relevance(self) -> float:
        scores = [
            score
            for score, present in (
                (self.full_text_score, self.has_full_text_score),
                (self.vector_score, self.has_vector_score),
            )
            if present
        ]
        return sum(scores) / len(scores) if scores else 0.0


class MemoryRetrievalService:
    """Select relevant, safe, and currently eligible memory records.

    ``full_text`` and ``vector_index`` are optional to preserve the M02
    bootstrap fallback: a fresh store can still answer metadata queries before
    indexes are wired.  When both are present, their local candidate scores are
    merged by record ID and ranked deterministically.  No indexed text or
    vector is copied into a ``MemoryHit``.
    """

    def __init__(
        self,
        store: MemoryStore,
        full_text: FullTextIndex | None = None,
        vector_index: VectorIndex | None = None,
        embedder: Any | None = None,
        *,
        candidate_limit: int = 100,
    ) -> None:
        if not isinstance(candidate_limit, int) or isinstance(candidate_limit, bool) or candidate_limit < 1:
            raise ValueError("candidate_limit must be a positive integer")
        self._store = store
        self._full_text = full_text
        self._vector_index = vector_index
        self._embedder = embedder
        self._candidate_limit = candidate_limit

    def retrieve(self, query: MemoryQuery) -> list[MemoryHit]:
        """Return at most ``query.limit`` eligible hits in deterministic order."""

        if not isinstance(query, MemoryQuery):
            return []

        canonical = self._canonical_hits(query)
        if self._full_text is None and self._vector_index is None:
            return self._rank_store_hits(canonical, query)

        candidates = self._indexed_candidates(query, canonical)
        # A missing or empty secondary index must not make the canonical store
        # disappear.  This also keeps the service useful during index rebuilds.
        if not candidates:
            return self._rank_store_hits(canonical, query)

        topic_cache: dict[str, bool] = {}
        eligible: list[_Candidate] = []
        for candidate in candidates.values():
            if not self._eligible(candidate.metadata, query, topic_cache):
                continue
            eligible.append(candidate)

        eligible.sort(key=lambda candidate: self._sort_key(candidate, candidate.relevance))
        return [self._as_hit(candidate) for candidate in eligible[: query.limit]]

    def _canonical_hits(self, query: MemoryQuery) -> dict[str, MemoryHit]:
        """Load safe canonical metadata when the injected store can provide it."""

        try:
            result = self._store.query(query)
        except Exception:
            return {}
        if isinstance(result, Err):
            return {}
        if not isinstance(result, Ok):
            return {}
        return {str(hit.record_id): hit for hit in result.value if isinstance(hit, MemoryHit)}

    def _rank_store_hits(self, canonical: dict[str, MemoryHit], query: MemoryQuery) -> list[MemoryHit]:
        candidates: list[_Candidate] = []
        topic_cache: dict[str, bool] = {}
        for hit in canonical.values():
            try:
                metadata = CandidateMetadata.from_hit(hit, topic_key=query.topic_key)
            except (TypeError, ValueError):
                continue
            candidate = _Candidate(metadata, canonical=hit)
            if self._eligible(metadata, query, topic_cache):
                candidates.append(candidate)
        candidates.sort(key=lambda candidate: self._sort_key(candidate, candidate.canonical.relevance_score if candidate.canonical else 0.0))
        return [self._as_hit(candidate, score=candidate.canonical.relevance_score if candidate.canonical else 0.0) for candidate in candidates[: query.limit]]

    def _indexed_candidates(
        self, query: MemoryQuery, canonical: dict[str, MemoryHit]
    ) -> dict[str, _Candidate]:
        index_filter = IndexFilter(
            include_forgotten=False,
            topic_key=query.topic_key,
            # Memory retrieval feeds model context.  Sensitive values are
            # never eligible, even if an Owner asks a direct topic question.
            sensitivity=SensitivityClass.NORMAL,
            direct_question=query.direct_question,
        )
        merged: dict[str, _Candidate] = {}

        if self._full_text is not None:
            try:
                full_text_hits = self._full_text.search(
                    query.query_text, self._candidate_limit, index_filter
                )
            except Exception:
                full_text_hits = []
            for hit in full_text_hits:
                metadata = hit.metadata
                candidate = self._candidate_for(metadata, canonical, merged)
                if candidate is not None:
                    candidate.full_text_score = max(candidate.full_text_score, float(hit.score))
                    candidate.has_full_text_score = candidate.has_full_text_score or float(hit.score) > 0.0

        if self._vector_index is not None and self._embedder is not None and query.query_text:
            try:
                vectors = self._embedder.embed([query.query_text], "query")
                vector = vectors[0] if isinstance(vectors, list) and len(vectors) == 1 else None
                vector_hits = (
                    self._vector_index.search(vector, self._candidate_limit, index_filter)
                    if vector is not None
                    else []
                )
            except Exception:
                vector_hits = []
            for hit in vector_hits:
                metadata = hit.metadata or self._metadata_for_record(hit.record_id, canonical)
                if metadata is None:
                    # A vector without safe metadata cannot cross the retrieval
                    # boundary, even when its score is otherwise valid.
                    continue
                candidate = self._candidate_for(metadata, canonical, merged)
                if candidate is not None:
                    # Cosine indexes may return negative values.  Negative
                    # similarity is non-relevant for this ranking model.
                    candidate.vector_score = max(candidate.vector_score, max(0.0, float(hit.score)))
                    candidate.has_vector_score = True
        return merged

    @staticmethod
    def _metadata_for_record(record_id, canonical: dict[str, MemoryHit]) -> CandidateMetadata | None:
        hit = canonical.get(str(record_id))
        if hit is None:
            return None
        try:
            return CandidateMetadata.from_hit(hit)
        except (TypeError, ValueError):
            return None

    def _candidate_for(
        self,
        metadata: CandidateMetadata,
        canonical: dict[str, MemoryHit],
        merged: dict[str, _Candidate],
    ) -> _Candidate | None:
        if not isinstance(metadata, CandidateMetadata):
            return None
        key = str(metadata.record_id)
        canonical_hit = canonical.get(key)
        if canonical_hit is not None:
            # The canonical store wins for lifecycle, version, source, and
            # sensitivity state.  Indexes are secondary and may be stale during
            # a forget or supersession transaction.
            try:
                canonical_metadata = CandidateMetadata.from_hit(
                    canonical_hit,
                    topic_key=metadata.topic_key,
                    forgotten=metadata.forgotten or canonical_hit.lifecycle is LifecycleState.FORGOTTEN,
                )
            except (TypeError, ValueError):
                return None
            metadata = canonical_metadata
        candidate = merged.get(key)
        if candidate is None:
            candidate = _Candidate(metadata, canonical=canonical_hit)
            merged[key] = candidate
        elif self._version_key(metadata) > self._version_key(candidate.metadata):
            candidate.metadata = metadata
            candidate.canonical = canonical_hit
        return candidate

    def _eligible(
        self,
        metadata: CandidateMetadata,
        query: MemoryQuery,
        topic_cache: dict[str, bool],
    ) -> bool:
        if metadata.forgotten or metadata.lifecycle in {
            LifecycleState.FORGOTTEN,
            LifecycleState.SUPERSEDED,
        }:
            return False
        if metadata.sensitivity is not SensitivityClass.NORMAL:
            return False
        if query.topic_key is not None and metadata.topic_key != query.topic_key:
            return False
        if query.direct_question or metadata.topic_key is None:
            return True
        topic = metadata.topic_key
        if topic not in topic_cache:
            topic_cache[topic] = self._is_topic_paused(topic)
        return not topic_cache[topic]

    def _is_topic_paused(self, topic_key: str) -> bool:
        get_topic_state = getattr(self._store, "get_topic_state", None)
        if not callable(get_topic_state):
            return False
        try:
            result = get_topic_state(topic_key)
        except Exception:
            # Topic-state uncertainty must not cause a proactive mention.
            return True
        if isinstance(result, Err):
            return True
        if isinstance(result, Ok):
            state = result.value
            return bool(state is not None and state.paused)
        return True

    def _source_confidence(self, source_id) -> float:
        get_source = getattr(self._store, "get_source", None)
        if not callable(get_source):
            return 0.0
        try:
            result = get_source(source_id)
        except Exception:
            return 0.0
        if isinstance(result, Ok):
            source = result.value
            return _SOURCE_CONFIDENCE.get(getattr(source, "source_kind", None), 0.0)
        return 0.0

    def _sort_key(self, candidate: _Candidate, relevance: float) -> tuple[float, float, float, int, str, str]:
        metadata = candidate.metadata
        return (
            -relevance,
            -metadata.created_at.timestamp(),
            -self._source_confidence(metadata.source_id),
            -_VERSION_PRIORITY.get(metadata.lifecycle, 0),
            str(metadata.record_id),
            str(metadata.version_id),
        )

    @staticmethod
    def _version_key(metadata: CandidateMetadata) -> tuple[int, float, str]:
        return (
            _VERSION_PRIORITY.get(metadata.lifecycle, 0),
            metadata.created_at.timestamp(),
            str(metadata.version_id),
        )

    def _as_hit(self, candidate: _Candidate, *, score: float | None = None) -> MemoryHit:
        metadata = candidate.metadata
        canonical = candidate.canonical
        hit = MemoryHit(
            metadata.record_id,
            metadata.version_id,
            metadata.source_id,
            candidate.relevance if score is None else score,
            metadata.created_at,
            metadata.sensitivity,
            metadata.lifecycle,
            metadata.token_count,
            canonical.safe_summary if canonical is not None else "",
            metadata.subject_key,
            metadata.record_kind,
        )
        return self._with_current_content(hit)

    def _with_current_content(self, hit: MemoryHit) -> MemoryHit:
        """Attach a bounded summary of the current version for eligible records.

        The canonical store's ``query`` returns metadata only.  A model can
        only use a retrieved memory if the context contains some of its
        content, so retrieval resolves the current version for safe, active,
        non-sensitive records and puts a bounded plain-text summary into
        ``safe_summary``.  Retrieval results still flow through the
        Sensitivity Gate before any provider call.  Stores without version
        lookups (or with a summary already supplied) are left unchanged.
        """
        if hit.safe_summary:
            return hit
        if hit.sensitivity is not SensitivityClass.NORMAL:
            return hit
        if hit.lifecycle in {LifecycleState.FORGOTTEN, LifecycleState.SUPERSEDED}:
            return hit
        list_versions = getattr(self._store, "list_versions", None)
        if not callable(list_versions):
            return hit
        try:
            result = list_versions(hit.record_id)
        except Exception:
            return hit
        if not isinstance(result, Ok):
            return hit
        for version in result.value:
            if str(getattr(version, "version_id", "")) != str(hit.version_id):
                continue
            payload = getattr(version, "encrypted_content", b"")
            if isinstance(payload, (bytes, bytearray, memoryview)):
                try:
                    text = bytes(payload).decode("utf-8")
                except UnicodeDecodeError:
                    return hit
            elif isinstance(payload, str):
                text = payload
            else:
                return hit
            text = " ".join(text.split())
            if not text:
                return hit
            if len(text) > _MAX_SUMMARY_CHARS:
                text = text[: _MAX_SUMMARY_CHARS - 1].rstrip() + "\u2026"
            try:
                return replace(hit, safe_summary=text)
            except Exception:
                return hit
        return hit


StoreRetrievalService = MemoryRetrievalService

__all__ = ["MemoryRetrievalService", "StoreRetrievalService"]
