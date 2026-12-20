from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.errors import FailureCode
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
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self):
        return AT


def open_store(path: Path):
    result = SqliteMemoryStore.open(path, FixedClock())
    assert isinstance(result, Ok), result
    return result.value


def seed_topic_record(store, *, record_id: str = "record-1", topic: str = "music") -> None:
    source_id = SourceId(f"source-{record_id}")
    record_source = MemorySource(
        source_id,
        SourceKind.SYSTEM,
        AT,
        provenance_label="fictional topic fixture",
    )
    record = MemoryRecord(
        RecordId(record_id),
        "owner",
        "preference",
        MemoryVersionId(f"version-{record_id}"),
        source_id,
        SensitivityClass.NORMAL,
        TopicState(topic, False, source_id, AT),
        AT,
        AT,
    )
    version = MemoryVersion(
        MemoryVersionId(f"version-{record_id}"),
        RecordId(record_id),
        source_id,
        f"digest-{record_id}",
        AT,
        b"encrypted-fictional-topic",
        author=VersionAuthor.SYSTEM,
    )
    assert store.append_record(record, source=record_source, version=version) == Ok(record.record_id)


def test_pause_normalizes_topic_and_records_owner_command_source(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_topic_record(store)
        service = MemoryService(store, FixedClock())

        result = service.pause_topic("  Music ", CommandId("command-pause-1"))

        assert isinstance(result, Ok)
        assert result.value.topic_key == "music"
        assert result.value.paused is True
        source = store.get_source(result.value.source_id)
        assert isinstance(source, Ok)
        assert source.value.source_kind is SourceKind.OWNER_COMMAND
        assert source.value.command_id == CommandId("command-pause-1")
        assert source.value.provenance_label == "owner pause"
    finally:
        store.close()


def test_repeating_same_pause_command_is_idempotent(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_topic_record(store)
        service = MemoryService(store, FixedClock())
        first = service.pause_topic("music", CommandId("command-pause-2"))
        second = service.pause_topic(" MUSIC ", CommandId("command-pause-2"))

        assert isinstance(first, Ok) and isinstance(second, Ok)
        assert second.value == first.value
        assert store.connection.execute("SELECT COUNT(*) FROM sources").fetchone() == (2,)
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (1,)
    finally:
        store.close()


def test_pause_filters_proactive_queries_but_direct_owner_question_overrides(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_topic_record(store)
        service = MemoryService(store, FixedClock())
        assert isinstance(service.pause_topic("music", CommandId("command-pause-3")), Ok)

        proactive = store.query(MemoryQuery(topic_key=" MUSIC "))
        direct = store.query(MemoryQuery(topic_key=" MUSIC ", direct_question=True))

        assert isinstance(proactive, Ok) and proactive.value == []
        assert isinstance(direct, Ok)
        assert [hit.record_id for hit in direct.value] == [RecordId("record-1")]
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (1,)
    finally:
        store.close()


def test_resume_restores_proactive_eligibility_and_keeps_command_provenance(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_topic_record(store)
        service = MemoryService(store, FixedClock())
        assert isinstance(service.pause_topic("music", CommandId("command-pause-4")), Ok)

        resumed = service.resume_topic(" MUSIC ", CommandId("command-resume-4"))
        proactive = store.query(MemoryQuery(topic_key="music"))
        current = service.topic_state("music")

        assert isinstance(resumed, Ok) and resumed.value.paused is False
        assert isinstance(proactive, Ok)
        assert [hit.record_id for hit in proactive.value] == [RecordId("record-1")]
        assert isinstance(current, Ok) and current.value == resumed.value
        source = store.get_source(resumed.value.source_id)
        assert isinstance(source, Ok)
        assert source.value.source_kind is SourceKind.OWNER_COMMAND
        assert source.value.command_id == CommandId("command-resume-4")
    finally:
        store.close()


def test_retrieval_round_trip_retains_paused_record_and_restores_proactive_results(store_path: Path) -> None:
    """Topic controls affect retrieval eligibility, not canonical retention."""
    store = open_store(store_path)
    try:
        seed_topic_record(store)
        service = MemoryService(store, FixedClock())
        retrieval = MemoryRetrievalService(store)
        assert isinstance(service.pause_topic("music", CommandId("command-pause-retrieval")), Ok)

        assert retrieval.retrieve(MemoryQuery(topic_key="music")) == []
        direct = retrieval.retrieve(MemoryQuery(topic_key="music", direct_question=True))
        assert [hit.record_id for hit in direct] == [RecordId("record-1")]
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (1,)

        assert isinstance(service.resume_topic("music", CommandId("command-resume-retrieval")), Ok)
        restored = retrieval.retrieve(MemoryQuery(topic_key="music"))
        assert [hit.record_id for hit in restored] == [RecordId("record-1")]
    finally:
        store.close()


def test_invalid_topic_command_returns_safe_validation_failure(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock())
        result = service.pause_topic("\n", CommandId("command-invalid"))
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION
    finally:
        store.close()


def test_topic_state_isolated_between_memory_stores(store_path: Path, tmp_path: Path) -> None:
    first_store = open_store(store_path)
    second_store = open_store(tmp_path / "second.sqlite3")
    try:
        seed_topic_record(first_store)
        seed_topic_record(second_store)
        first = MemoryService(first_store, FixedClock())
        second = MemoryService(second_store, FixedClock())

        assert isinstance(first.pause_topic("music", CommandId("command-store-1")), Ok)
        first_query = first_store.query(MemoryQuery(topic_key="music"))
        second_query = second_store.query(MemoryQuery(topic_key="music"))
        second_state = second.topic_state("music")

        assert isinstance(first_query, Ok) and first_query.value == []
        assert isinstance(second_query, Ok)
        assert [hit.record_id for hit in second_query.value] == [RecordId("record-1")]
        assert isinstance(second_state, Ok) and second_state.value is not None
        assert second_state.value.paused is False
    finally:
        first_store.close()
        second_store.close()
