"""Unit contracts for M02 retrieval relevance and eligibility rules."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from mellow.memory.types import (
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    TopicState,
)
from mellow.ports.retrieval import CandidateMetadata, FullTextItem
from mellow.retrieval import MemoryRetrievalService
from mellow.adapters.retrieval import InMemoryNormalizedFullTextIndex
from mellow.shared.types import Ok


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class RetrievalStore:
    """Small state-backed store double for the retrieval port."""

    def __init__(self, hits: list[MemoryHit], paused_topics: set[str] | None = None) -> None:
        self.hits = {str(hit.record_id): hit for hit in hits}
        self.paused_topics = paused_topics or set()

    def query(self, _query: MemoryQuery):
        return Ok(list(self.hits.values()))

    def get_topic_state(self, topic_key: str):
        if topic_key in self.paused_topics:
            return Ok(TopicState(topic_key, True, SourceId("topic-source"), NOW))
        return Ok(None)


def memory_hit(
    record_id: str,
    *,
    created_at: datetime = NOW,
    lifecycle: LifecycleState = LifecycleState.ACTIVE,
    sensitivity: SensitivityClass = SensitivityClass.NORMAL,
    subject_key: str = "owner",
    record_kind: str = "preference",
    summary: str = "safe summary",
) -> MemoryHit:
    return MemoryHit(
        RecordId(record_id),
        MemoryVersionId(f"version-{record_id}"),
        SourceId("source-system"),
        0.0,
        created_at,
        sensitivity,
        lifecycle,
        safe_summary=summary,
        subject_key=subject_key,
        record_kind=record_kind,
    )


def indexed_item(hit: MemoryHit, text: str, *, topic_key: str | None = None, forgotten: bool = False) -> FullTextItem:
    return FullTextItem(
        CandidateMetadata(
            hit.record_id,
            hit.version_id,
            hit.source_id,
            hit.subject_key,
            hit.record_kind,
            topic_key,
            hit.sensitivity,
            hit.lifecycle,
            forgotten,
            hit.created_at,
        ),
        text,
    )


def test_retrieval_ranks_relevant_candidates_and_filters_ineligible_state() -> None:
    relevant = memory_hit("relevant", created_at=NOW + timedelta(minutes=1))
    unrelated = memory_hit("unrelated", subject_key="unrelated")
    paused = memory_hit("paused", subject_key="health")
    forgotten = memory_hit("forgotten", lifecycle=LifecycleState.FORGOTTEN)
    sensitive = memory_hit("sensitive", sensitivity=SensitivityClass.SENSITIVE)
    store = RetrievalStore([relevant, unrelated, paused, forgotten, sensitive], {"health"})
    index = InMemoryNormalizedFullTextIndex()
    index.upsert([
        indexed_item(relevant, "tea coffee"),
        indexed_item(unrelated, "unrelated"),
        indexed_item(paused, "tea health", topic_key="health"),
        # The stale index says active, so the canonical forgotten state must win.
        indexed_item(forgotten, "tea forgotten", forgotten=False),
        indexed_item(sensitive, "tea sensitive"),
    ])

    results = MemoryRetrievalService(store, full_text=index).retrieve(
        MemoryQuery(query_text="tea coffee", limit=10)
    )

    assert [item.record_id for item in results] == [relevant.record_id]


def test_direct_topic_question_overrides_pause_without_reviving_forgotten_records() -> None:
    paused = memory_hit("paused-topic", subject_key="health")
    forgotten = memory_hit("forgotten-topic", subject_key="health", lifecycle=LifecycleState.FORGOTTEN)
    store = RetrievalStore([paused, forgotten], {"health"})
    index = InMemoryNormalizedFullTextIndex()
    index.upsert([
        indexed_item(paused, "health appointment", topic_key="health"),
        indexed_item(forgotten, "health history", topic_key="health", forgotten=False),
    ])
    service = MemoryRetrievalService(store, full_text=index)

    proactive = service.retrieve(MemoryQuery(query_text="health", topic_key="health", limit=10))
    direct = service.retrieve(
        MemoryQuery(query_text="health", topic_key="health", direct_question=True, limit=10)
    )

    assert proactive == []
    assert [item.record_id for item in direct] == [paused.record_id]
    assert all(item.lifecycle is not LifecycleState.FORGOTTEN for item in direct)
