"""Property 6: Retrieval reference-model equivalence (M02 task 11.6).

For every generated query, record set, relevance score, recency value, pause
state, and retention budget, the Retrieval Service returns the same retained
record order and omission decisions as the deterministic reference selector.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from mellow.memory.types import (
    CommandId,
    ExchangeId,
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
from mellow.ports.retrieval import CandidateMetadata, FullTextHit, IndexFilter
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_SOURCE_CONFIDENCE = {
    SourceKind.OWNER_COMMAND: 1.0,
    SourceKind.EXCHANGE: 0.8,
    SourceKind.SYSTEM: 0.6,
}
_VERSION_PRIORITY = {
    "active": 3,
    "paused": 2,
    "in_progress": 1,
    "superseded": 0,
    "forgotten": -1,
}
_TOPICS = ["music", "travel", "work"]


class _FullText:
    def __init__(self, hits: list[FullTextHit]) -> None:
        self.hits = hits

    def search(self, _query: str, _k: int, _filter: IndexFilter) -> list[FullTextHit]:
        return list(self.hits)


class _Store:
    def __init__(
        self,
        hits: list[MemoryHit],
        paused: set[str],
        sources: dict[str, SourceKind],
    ) -> None:
        self.hits = hits
        self.paused = paused
        self.sources = sources

    def query(self, _query: MemoryQuery):
        return Ok(list(self.hits))

    def get_topic_state(self, topic_key: str):
        return Ok(
            TopicState(
                topic_key,
                topic_key in self.paused,
                SourceId("topic-state-source"),
                AT,
            )
        )

    def get_source(self, source_id: SourceId):
        kind = self.sources[str(source_id)]
        if kind is SourceKind.EXCHANGE:
            return Ok(
                MemorySource(
                    source_id,
                    kind,
                    AT,
                    exchange_id=ExchangeId("exchange-1"),
                )
            )
        if kind is SourceKind.OWNER_COMMAND:
            return Ok(
                MemorySource(
                    source_id,
                    kind,
                    AT,
                    command_id=CommandId("command-1"),
                )
            )
        return Ok(MemorySource(source_id, kind, AT))


@st.composite
def query_scenarios(draw):
    count = draw(st.integers(min_value=1, max_value=7))
    records = []
    for _ in range(count):
        records.append(
            (
                draw(
                    st.sampled_from(
                        [
                            SourceKind.SYSTEM,
                            SourceKind.EXCHANGE,
                            SourceKind.OWNER_COMMAND,
                        ]
                    )
                ),
                draw(st.sampled_from([None, *_TOPICS])),
                draw(
                    st.sampled_from(
                        [
                            SensitivityClass.NORMAL,
                            SensitivityClass.NORMAL,
                            SensitivityClass.NORMAL,
                            SensitivityClass.PRIVATE,
                            SensitivityClass.SENSITIVE,
                            SensitivityClass.SECRET,
                        ]
                    )
                ),
                draw(
                    st.sampled_from(
                        [
                            "active",
                            "active",
                            "active",
                            "paused",
                            "in_progress",
                            "superseded",
                            "forgotten",
                        ]
                    )
                ),
                draw(st.integers(min_value=0, max_value=3)),
                draw(st.sampled_from([0.0, 0.25, 0.5, 0.75, 1.0])),
            )
        )
    paused_topics = draw(
        st.sets(st.sampled_from(_TOPICS), max_size=len(_TOPICS))
    )
    query_topic = draw(st.sampled_from([None, *_TOPICS]))
    direct_question = draw(st.booleans())
    query_text = draw(st.sampled_from(["", "music", "tea"]))
    limit = draw(st.integers(min_value=1, max_value=count + 1))
    return (
        records,
        paused_topics,
        query_topic,
        direct_question,
        query_text,
        limit,
    )


def _reference_selection(
    records,
    paused_topics: set[str],
    query_topic: str | None,
    direct_question: bool,
    limit: int,
) -> list[tuple[int, float]]:
    eligible: list[tuple[int, float, float, float, int, str, str]] = []
    for index, (
        source_kind,
        topic,
        sensitivity,
        lifecycle,
        offset,
        relevance,
    ) in enumerate(records):
        if lifecycle in {"forgotten", "superseded"}:
            continue
        if sensitivity is not SensitivityClass.NORMAL:
            continue
        if query_topic is not None and topic != query_topic:
            continue
        if not direct_question and topic is not None and topic in paused_topics:
            continue
        created_at = AT + timedelta(seconds=offset)
        eligible.append(
            (
                -relevance,
                -created_at.timestamp(),
                -_SOURCE_CONFIDENCE[source_kind],
                -_VERSION_PRIORITY[lifecycle],
                index,
                f"record-{index}",
                f"version-{index}",
            )
        )
    eligible.sort(key=lambda item: item[:4] + (item[5], item[6]))
    return [(index, -first) for index, *rest in ()] if False else [
        (item[4], -item[0]) for item in eligible[:limit]
    ]


@given(scenario=query_scenarios())
def test_retrieval_matches_deterministic_reference_model(scenario) -> None:
    """**Validates: Requirements 4.1, 4.4, 4.5, 7.1**"""
    (
        records,
        paused_topics,
        query_topic,
        direct_question,
        query_text,
        limit,
    ) = scenario
    hits: list[MemoryHit] = []
    full_text_hits: list[FullTextHit] = []
    sources: dict[str, SourceKind] = {}
    for index, (
        source_kind,
        topic,
        sensitivity,
        lifecycle_name,
        offset,
        relevance,
    ) in enumerate(records):
        from mellow.memory.types import LifecycleState

        lifecycle = LifecycleState(lifecycle_name)
        created_at = AT + timedelta(seconds=offset)
        source_id = SourceId(f"source-{index}")
        sources[str(source_id)] = source_kind
        metadata = CandidateMetadata(
            RecordId(f"record-{index}"),
            MemoryVersionId(f"version-{index}"),
            source_id,
            "owner",
            "preference",
            topic,
            sensitivity,
            lifecycle,
            lifecycle is LifecycleState.FORGOTTEN,
            created_at,
            0,
        )
        hits.append(
            MemoryHit(
                metadata.record_id,
                metadata.version_id,
                metadata.source_id,
                relevance,
                created_at,
                sensitivity,
                lifecycle,
                0,
                "",
                "owner",
                "preference",
            )
        )
        full_text_hits.append(FullTextHit(metadata, relevance))

    store = _Store(hits, set(paused_topics), sources)
    retrieval = MemoryRetrievalService(store, full_text=_FullText(full_text_hits))
    query = MemoryQuery(
        query_text=query_text,
        topic_key=query_topic,
        limit=limit,
        direct_question=direct_question,
    )
    results = retrieval.retrieve(query)
    expected = _reference_selection(
        records,
        set(paused_topics),
        query_topic,
        direct_question,
        limit,
    )

    assert [
        (int(str(hit.record_id).split("-")[1]), hit.relevance_score)
        for hit in results
    ] == expected
    for hit in results:
        index = int(str(hit.record_id).split("-")[1])
        source_kind, topic, sensitivity, lifecycle_name, offset, relevance = records[index]
        assert hit.version_id == MemoryVersionId(f"version-{index}")
        assert hit.source_id == SourceId(f"source-{index}")
        assert hit.lifecycle.value == lifecycle_name
        assert hit.sensitivity is sensitivity
        assert hit.relevance_score == relevance
        assert hit.created_at == AT + timedelta(seconds=offset)
    assert len(results) == min(len(expected), limit)
