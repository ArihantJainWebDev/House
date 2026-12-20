"""Focused deterministic tests for the M02 hybrid retrieval service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from mellow.memory.types import (
    CommandId,
    ExchangeId,
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemorySource,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
)
from mellow.ports.retrieval import CandidateMetadata, FullTextHit, Hit, IndexFilter
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedFullText:
    def __init__(self, hits: list[FullTextHit]) -> None:
        self.hits = hits

    def search(self, _query: str, _k: int, _filter: IndexFilter) -> list[FullTextHit]:
        return list(self.hits)


class FixedVector:
    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits

    def search(self, _query, _k: int, _filter: IndexFilter) -> list[Hit]:
        return list(self.hits)


class FixedEmbedder:
    def embed(self, _texts: list[str], purpose: str):
        assert purpose == "query"
        return [(1.0, 0.0)]


class Store:
    def __init__(self, hits: list[MemoryHit], *, paused: set[str] = set(), sources: dict[str, SourceKind] | None = None) -> None:
        self.hits = hits
        self.paused = paused
        self.sources = sources or {}

    def query(self, _query: MemoryQuery):
        return Ok(list(self.hits))

    def get_topic_state(self, topic_key: str):
        return Ok(TopicState(topic_key, topic_key in self.paused, SourceId("topic-source"), AT))

    def get_source(self, source_id: SourceId):
        kind = self.sources.get(str(source_id), SourceKind.SYSTEM)
        if kind is SourceKind.EXCHANGE:
            source = MemorySource(source_id, kind, AT, exchange_id=ExchangeId("exchange-1"))
        elif kind is SourceKind.OWNER_COMMAND:
            source = MemorySource(source_id, kind, AT, command_id=CommandId("command-1"))
        else:
            source = MemorySource(source_id, kind, AT)
        return Ok(source)


def metadata(record_id: str, *, source: str = "source-system", topic: str | None = "music", lifecycle: LifecycleState = LifecycleState.ACTIVE, created_at: datetime = AT, forgotten: bool = False) -> CandidateMetadata:
    return CandidateMetadata(
        RecordId(record_id),
        MemoryVersionId(f"version-{record_id}"),
        SourceId(source),
        "owner",
        "preference",
        topic,
        SensitivityClass.NORMAL,
        lifecycle,
        forgotten,
        created_at,
        4,
    )


def hit(item: CandidateMetadata, *, score: float = 0.0, summary: str = "safe summary") -> MemoryHit:
    return MemoryHit(
        item.record_id,
        item.version_id,
        item.source_id,
        score,
        item.created_at,
        item.sensitivity,
        item.lifecycle,
        item.token_count,
        summary,
        item.subject_key,
        item.record_kind,
    )


def service(candidates: list[CandidateMetadata], full_scores: list[float], vector_scores: list[float], *, paused: set[str] = set(), sources: dict[str, SourceKind] | None = None) -> MemoryRetrievalService:
    canonical = [hit(item) for item in candidates]
    return MemoryRetrievalService(
        Store(canonical, paused=paused, sources=sources),
        FixedFullText([FullTextHit(item, score) for item, score in zip(candidates, full_scores, strict=True)]),
        FixedVector([Hit(item.record_id, score, item) for item, score in zip(candidates, vector_scores, strict=True)]),
        FixedEmbedder(),
    )


def test_hybrid_merge_combines_full_text_and_vector_candidates() -> None:
    first = metadata("record-1")
    second = metadata("record-2")
    retrieval = service([first, second], [1.0, 0.0], [0.8, 0.6])

    results = retrieval.retrieve(MemoryQuery(query_text="music", limit=2))

    assert [item.record_id for item in results] == [first.record_id, second.record_id]
    assert results[0].relevance_score == 0.9
    assert results[1].relevance_score == 0.6


def test_ranking_uses_recency_then_source_confidence_then_version_state() -> None:
    recent_system = metadata("record-recent-system", created_at=AT + timedelta(days=1))
    recent_owner = metadata("record-recent-owner", source="source-owner", created_at=AT + timedelta(days=1))
    active = metadata("record-active", created_at=AT)
    paused_state = metadata("record-paused-state", lifecycle=LifecycleState.PAUSED, created_at=AT)
    sources = {"source-owner": SourceKind.OWNER_COMMAND}
    retrieval = service(
        [recent_system, recent_owner, active, paused_state],
        [0.8, 0.8, 0.8, 0.8],
        [0.8, 0.8, 0.8, 0.8],
        sources=sources,
    )

    results = retrieval.retrieve(MemoryQuery(query_text="music", direct_question=True, limit=4))

    assert [item.record_id for item in results] == [
        recent_owner.record_id,
        recent_system.record_id,
        active.record_id,
        paused_state.record_id,
    ]


def test_forgotten_candidates_are_removed_even_for_direct_questions() -> None:
    forgotten = metadata("record-forgotten", forgotten=True)
    current = metadata("record-current")
    retrieval = service([forgotten, current], [1.0, 1.0], [1.0, 1.0])

    results = retrieval.retrieve(MemoryQuery(query_text="music", direct_question=True, limit=5))

    assert [item.record_id for item in results] == [current.record_id]


def test_paused_topics_are_filtered_proactively() -> None:
    paused = metadata("record-paused")
    active = metadata("record-active", topic="travel")
    retrieval = service([paused, active], [1.0, 1.0], [1.0, 1.0], paused={"music"})

    results = retrieval.retrieve(MemoryQuery(query_text="topics", limit=5))

    assert [item.record_id for item in results] == [active.record_id]


def test_direct_topic_retrieval_overrides_pause_without_bypassing_other_filters() -> None:
    paused = metadata("record-paused")
    retrieval = service([paused], [1.0], [1.0], paused={"music"})

    results = retrieval.retrieve(MemoryQuery(query_text="music", topic_key="music", direct_question=True))

    assert [item.record_id for item in results] == [paused.record_id]


def test_superseded_candidate_is_replaced_by_current_canonical_version() -> None:
    old = metadata("record-1", lifecycle=LifecycleState.SUPERSEDED, created_at=AT)
    current = metadata("record-1", created_at=AT + timedelta(days=1))
    # The canonical store reports the current version while a stale index still
    # returns the superseded version for the same record ID.
    store = Store([hit(current)])
    retrieval = MemoryRetrievalService(
        store,
        FixedFullText([FullTextHit(old, 1.0)]),
        FixedVector([Hit(old.record_id, 1.0, old)]),
        FixedEmbedder(),
    )

    results = retrieval.retrieve(MemoryQuery(query_text="music"))

    assert [(item.record_id, item.version_id) for item in results] == [(current.record_id, current.version_id)]


def test_safe_hit_metadata_does_not_include_indexed_text() -> None:
    item = metadata("record-safe")
    retrieval = service([item], [1.0], [0.0])

    result = retrieval.retrieve(MemoryQuery(query_text="fictional private text"))[0]

    assert result.safe_summary == "safe summary"
    assert "fictional private text" not in repr(result)
    assert result.subject_key == "owner"
    assert result.record_kind == "preference"
