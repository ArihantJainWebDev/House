"""Property 4: Forgetting removes retrieval eligibility (M02 task 11.4).

For every Memory Store and forget selector, after forgetting completes, no
future proactive Retrieval Service result contains a matching record, while
unrelated records and the canonical audit state remain unchanged.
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
    LifecycleState,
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
from mellow.ports.memory import ForgetSelector
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_SUBJECTS = ("owner", "music-fan", "traveler")
_SOURCES = ("source-shared", "source-a", "source-b")
_TOPICS = ("music", "travel", "work")


@st.composite
def store_and_selector(draw):
    count = draw(st.integers(min_value=1, max_value=5))
    subjects = draw(
        st.lists(
            st.sampled_from(_SUBJECTS), min_size=count, max_size=count
        )
    )
    sources = draw(
        st.lists(st.sampled_from(_SOURCES), min_size=count, max_size=count)
    )
    topics = draw(
        st.lists(st.sampled_from(_TOPICS), min_size=count, max_size=count)
    )
    extra_versions = draw(
        st.lists(st.integers(min_value=0, max_value=1), min_size=count, max_size=count)
    )
    kind = draw(
        st.sampled_from(
            ["subject_key", "source_id", "record_id", "version_id", "none"]
        )
    )
    target = draw(st.integers(min_value=0, max_value=count - 1))
    version_pick = draw(
        st.integers(min_value=0, max_value=extra_versions[target])
    )
    return count, subjects, sources, topics, extra_versions, kind, target, version_pick


def _selector_for(
    kind: str,
    target: int,
    version_pick: int,
    subjects,
    sources,
) -> ForgetSelector:
    if kind == "subject_key":
        return ForgetSelector(subject_key=subjects[target])
    if kind == "source_id":
        return ForgetSelector(source_id=sources[target])
    if kind == "record_id":
        return ForgetSelector(record_id=f"record-{target}")
    if kind == "version_id":
        return ForgetSelector(version_id=f"version-{target}-{version_pick}")
    return ForgetSelector(record_id="missing-record")


def _expected_matches(
    selector: ForgetSelector,
    count: int,
    subjects,
    sources,
    extra_versions,
) -> set[int]:
    matched: set[int] = set()
    for index in range(count):
        if selector.subject_key is not None and subjects[index] == selector.subject_key.strip().casefold():
            matched.add(index)
        if selector.source_id is not None and sources[index] == selector.source_id.strip():
            matched.add(index)
        if selector.record_id is not None and f"record-{index}" == selector.record_id.strip():
            matched.add(index)
        if selector.version_id is not None:
            version_ids = {
                f"version-{index}-{step}"
                for step in range(extra_versions[index] + 1)
            }
            if selector.version_id.strip() in version_ids:
                matched.add(index)
    return matched


@given(scenario=store_and_selector())
def test_forgetting_removes_retrieval_eligibility(
    scenario, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 2.2, 2.3**"""
    count, subjects, sources, topics, extra_versions, kind, target, version_pick = scenario
    selector = _selector_for(kind, target, version_pick, subjects, sources)
    matching = _expected_matches(selector, count, subjects, sources, extra_versions)

    path = tmp_path / f"forget-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        service = MemoryService(store, fixed_clock)
        source_objects: dict[str, MemorySource] = {}
        record_states: dict[int, dict[str, object]] = {}
        for index in range(count):
            source_id = SourceId(sources[index])
            source = source_objects.get(str(source_id))
            if source is None:
                source = MemorySource(
                    source_id,
                    SourceKind.SYSTEM,
                    AT,
                    provenance_label="forgetting fixture",
                )
                source_objects[str(source_id)] = source
            timestamp = AT + timedelta(seconds=index)
            record_id = RecordId(f"record-{index}")
            initial_version = MemoryVersion(
                MemoryVersionId(f"version-{index}-0"),
                record_id,
                source_id,
                f"digest-{index}-0",
                timestamp,
                f"cipher-{index}-0".encode("utf-8"),
                author=VersionAuthor.OWNER,
            )
            record = MemoryRecord(
                record_id,
                subjects[index],
                "preference",
                initial_version.version_id,
                source_id,
                SensitivityClass.NORMAL,
                TopicState(topics[index], False, source_id, timestamp),
                timestamp,
                timestamp,
            )
            assert store.append_record(
                record, source=source, version=initial_version
            ) == Ok(record_id)
            versions = [initial_version]
            current = initial_version
            for step in range(1, extra_versions[index] + 1):
                corrected = MemoryVersion(
                    MemoryVersionId(f"version-{index}-{step}"),
                    record_id,
                    source_id,
                    f"digest-{index}-{step}",
                    timestamp + timedelta(milliseconds=500 * step),
                    f"cipher-{index}-{step}".encode("utf-8"),
                    supersedes_id=current.version_id,
                    author=VersionAuthor.OWNER,
                )
                assert service.supersede(record_id, corrected) == Ok(None)
                versions.append(corrected)
                current = corrected
            record_states[index] = {
                "record": record,
                "source": source,
                "versions": versions,
                "current": current,
            }

        retrieval = MemoryRetrievalService(store)
        all_ids = {f"record-{index}" for index in range(count)}
        baseline_proactive = retrieval.retrieve(MemoryQuery(limit=100))
        assert {str(hit.record_id) for hit in baseline_proactive} == all_ids

        result = service.forget(selector)
        assert result == Ok(None)

        unrelated = all_ids - {f"record-{index}" for index in matching}
        # No proactive or direct retrieval result contains a forgotten record.
        for query in (
            MemoryQuery(limit=100),
            MemoryQuery(limit=100, direct_question=True),
        ):
            results = retrieval.retrieve(query)
            assert {str(hit.record_id) for hit in results} == unrelated
            assert not {str(hit.record_id) for hit in results} & {
                f"record-{index}" for index in matching
            }

        store_proactive = store.query(MemoryQuery(limit=100))
        assert isinstance(store_proactive, Ok), store_proactive
        assert {str(hit.record_id) for hit in store_proactive.value} == unrelated

        # Full audit state still contains every record and its history.
        audited = store.query(
            MemoryQuery(limit=100, include_forgotten=True, direct_question=True)
        )
        assert isinstance(audited, Ok), audited
        hits = {str(hit.record_id): hit for hit in audited.value}
        assert set(hits) == all_ids
        for index in range(count):
            state = record_states[index]
            record = state["record"]
            versions = state["versions"]
            current = state["current"]
            hit = hits[f"record-{index}"]
            assert hit.version_id == current.version_id
            assert hit.source_id == record.source_id
            versions_result = store.list_versions(record.record_id)
            assert isinstance(versions_result, Ok), versions_result
            assert versions_result.value == versions
            source_result = store.get_source(record.source_id)
            assert isinstance(source_result, Ok), source_result
            assert source_result.value == state["source"]

            if index in matching:
                assert hit.lifecycle is LifecycleState.FORGOTTEN
            else:
                assert hit.lifecycle is LifecycleState.ACTIVE
                # Unrelated canonical metadata remains unchanged.
                assert hit.created_at == current.created_at
                assert hit.lifecycle is LifecycleState.ACTIVE
                assert hit.sensitivity is SensitivityClass.NORMAL

        inspected = service.inspect(limit=100)
        assert isinstance(inspected, Ok), inspected
        assert {str(item.hit.record_id) for item in inspected.value} == all_ids
        for item in inspected.value:
            index = int(str(item.hit.record_id).split("-")[1])
            assert item.versions == tuple(record_states[index]["versions"])
    finally:
        store.close()
