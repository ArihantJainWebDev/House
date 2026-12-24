"""Property 9: Topic pause/resume round trip (M02 task 11.9).

For every topic and Memory Store, pausing the topic removes it from proactive
retrieval without deleting it, and resuming the topic restores the prior
proactive eligibility set.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    CommandId,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_TOPICS = ["music", "travel", "work", "food"]


@st.composite
def topic_store_scenarios(draw):
    record_count = draw(st.integers(min_value=1, max_value=5))
    records = []
    for _ in range(record_count):
        records.append(
            (
                draw(st.sampled_from(_TOPICS)),
                draw(st.sampled_from(["owner", "friend"])),
                draw(
                    st.sampled_from(
                        [
                            SensitivityClass.NORMAL,
                            SensitivityClass.NORMAL,
                            SensitivityClass.NORMAL,
                            SensitivityClass.SENSITIVE,
                        ]
                    )
                ),
                draw(st.sampled_from([False, False, False, True])),
            )
        )
    pause_topics = draw(
        st.lists(
            st.sampled_from(_TOPICS),
            min_size=1,
            max_size=len(_TOPICS),
            unique=True,
        )
    )
    resume_reversed = draw(st.booleans())
    return records, pause_topics, resume_reversed


@given(scenario=topic_store_scenarios())
def test_topic_pause_resume_round_trip(
    scenario, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 7.1, 7.3**"""
    record_specs, pause_topics, resume_reversed = scenario
    path = tmp_path / f"topic-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        service = MemoryService(store, fixed_clock)
        retrieval = MemoryRetrievalService(store)
        record_ids: list[str] = []
        versions_by_record: dict[str, tuple[str, ...]] = {}
        for index, (topic, subject, sensitivity, forgotten) in enumerate(record_specs):
            timestamp = AT + timedelta(seconds=index)
            record_id = RecordId(f"record-{index}")
            source_id = SourceId(f"source-{index}")
            version_id = MemoryVersionId(f"version-{index}")
            source = MemorySource(
                source_id,
                SourceKind.SYSTEM,
                timestamp,
                provenance_label="topic round trip fixture",
            )
            record = MemoryRecord(
                record_id,
                subject,
                "preference",
                version_id,
                source_id,
                sensitivity,
                TopicState(topic, False, source_id, timestamp),
                timestamp,
                timestamp,
            )
            version = MemoryVersion(
                version_id,
                record_id,
                source_id,
                f"digest-{index}",
                timestamp,
                f"cipher-{index}".encode("utf-8"),
                author=VersionAuthor.OWNER,
            )
            assert store.append_record(
                record, source=source, version=version
            ) == Ok(record_id)
            if forgotten:
                from mellow.ports.memory import ForgetSelector

                assert store.forget(
                    ForgetSelector(record_id=str(record_id))
                ) == Ok(None)
            record_ids.append(str(record_id))
            versions_by_record[str(record_id)] = (str(version_id),)

        baseline_proactive = tuple(
            str(hit.record_id)
            for hit in retrieval.retrieve(MemoryQuery(limit=100))
        )
        baseline_direct = tuple(
            str(hit.record_id)
            for hit in retrieval.retrieve(
                MemoryQuery(limit=100, direct_question=True)
            )
        )

        def proactive_for(paused: set[str]) -> tuple[str, ...]:
            hidden = {
                f"record-{index}"
                for index, spec in enumerate(record_specs)
                if spec[0] in paused
            }
            return tuple(
                record_id
                for record_id in baseline_proactive
                if record_id not in hidden
            )

        def assert_not_deleted() -> None:
            audited = store.query(
                MemoryQuery(
                    limit=100,
                    include_forgotten=True,
                    direct_question=True,
                )
            )
            assert isinstance(audited, Ok), audited
            assert {str(hit.record_id) for hit in audited.value} == set(
                record_ids
            )
            inspected = service.inspect(limit=100)
            assert isinstance(inspected, Ok), inspected
            assert {str(item.hit.record_id) for item in inspected.value} == set(
                record_ids
            )
            for item in inspected.value:
                record_id = str(item.hit.record_id)
                assert tuple(
                    str(version.version_id) for version in item.versions
                ) == versions_by_record[record_id]

        assert_not_deleted()
        paused_so_far: set[str] = set()
        for step, topic in enumerate(pause_topics, start=1):
            paused_state = service.pause_topic(
                topic, CommandId(f"pause-{step}")
            )
            assert isinstance(paused_state, Ok), paused_state
            assert paused_state.value.paused is True
            paused_so_far.add(topic)

            proactive = tuple(
                str(hit.record_id)
                for hit in retrieval.retrieve(MemoryQuery(limit=100))
            )
            assert proactive == proactive_for(paused_so_far)
            assert not proactive or set(proactive).issubset(
                set(baseline_proactive)
            )

            direct = tuple(
                str(hit.record_id)
                for hit in retrieval.retrieve(
                    MemoryQuery(limit=100, direct_question=True)
                )
            )
            assert direct == baseline_direct

            store_proactive = store.query(MemoryQuery(limit=100))
            assert isinstance(store_proactive, Ok), store_proactive
            expected_store = {
                f"record-{index}"
                for index, spec in enumerate(record_specs)
                if not spec[3] and spec[0] not in paused_so_far
            }
            assert {
                str(hit.record_id) for hit in store_proactive.value
            } == expected_store

            assert_not_deleted()

        resume_order = (
            list(reversed(pause_topics)) if resume_reversed else list(pause_topics)
        )
        for step, topic in enumerate(resume_order, start=1):
            resumed_state = service.resume_topic(
                topic, CommandId(f"resume-{step}")
            )
            assert isinstance(resumed_state, Ok), resumed_state
            assert resumed_state.value.paused is False
            paused_so_far.remove(topic)

            proactive = tuple(
                str(hit.record_id)
                for hit in retrieval.retrieve(MemoryQuery(limit=100))
            )
            assert proactive == proactive_for(paused_so_far)

            direct = tuple(
                str(hit.record_id)
                for hit in retrieval.retrieve(
                    MemoryQuery(limit=100, direct_question=True)
                )
            )
            assert direct == baseline_direct
            assert_not_deleted()

        restored_proactive = tuple(
            str(hit.record_id)
            for hit in retrieval.retrieve(MemoryQuery(limit=100))
        )
        assert restored_proactive == baseline_proactive
        assert tuple(
            str(hit.record_id)
            for hit in retrieval.retrieve(
                MemoryQuery(limit=100, direct_question=True)
            )
        ) == baseline_direct
    finally:
        store.close()
