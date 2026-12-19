"""Focused integration coverage for the canonical M02 SQLite store."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.errors import FailureCode
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.ports.memory import ForgetSelector
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


def open_store(path: Path, fixed_clock, **kwargs):
    result = SqliteMemoryStore.open(path, fixed_clock, **kwargs)
    assert isinstance(result, Ok), result
    return result.value


def system_source(source_id: str) -> MemorySource:
    return MemorySource(SourceId(source_id), SourceKind.SYSTEM, AT, provenance_label="test")


def record(record_id: str, version_id: str, source_id: str = "source-1", *, topic_source: str | None = None):
    topic_source = topic_source or source_id
    return MemoryRecord(
        RecordId(record_id),
        "owner",
        "preference",
        MemoryVersionId(version_id),
        SourceId(source_id),
        SensitivityClass.NORMAL,
        TopicState("music", False, SourceId(topic_source), AT),
        AT,
        AT,
    )


def version(version_id: str, record_id: str, source_id: str, content: bytes, *, supersedes: str | None = None):
    return MemoryVersion(
        MemoryVersionId(version_id),
        RecordId(record_id),
        SourceId(source_id),
        f"digest-{version_id}",
        AT + timedelta(seconds=int(version_id.rsplit("-", 1)[-1]) if "-" in version_id else 0),
        content,
        MemoryVersionId(supersedes) if supersedes else None,
        VersionAuthor.OWNER,
    )


def test_completed_exchange_and_record_append_preserve_sources_and_history(store_path, fixed_clock):
    store = open_store(store_path, fixed_clock)
    try:
        exchange = Exchange(
            ExchangeId("exchange-1"), SessionId("session-1"), AT,
            user_turn="I like ambient music", assistant_turn="I will remember that",
            completed=True, completed_at=AT,
        )
        assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
        source = MemorySource(
            SourceId("source-1"), SourceKind.EXCHANGE, AT,
            exchange_id=exchange.exchange_id, provenance_label="conversation",
        )
        assert store.append_source(source) == Ok(source.source_id)
        item = record("record-1", "version-1")
        first = version("version-1", "record-1", "source-1", b"ciphertext-one")
        assert store.append_record(item, source=source, version=first) == Ok(item.record_id)
        hits = store.query(MemoryQuery(subject_key="owner"))
        assert isinstance(hits, Ok)
        assert [(hit.record_id, hit.version_id, hit.source_id) for hit in hits.value] == [
            (RecordId("record-1"), MemoryVersionId("version-1"), SourceId("source-1"))
        ]
        assert store.list_versions(item.record_id) == Ok([first])
    finally:
        store.close()


def test_supersede_appends_current_version_without_overwriting_history(store_path, fixed_clock):
    store = open_store(store_path, fixed_clock)
    try:
        source = system_source("source-1")
        correction_source = system_source("source-2")
        assert store.append_source(source) == Ok(source.source_id)
        assert store.append_source(correction_source) == Ok(correction_source.source_id)
        item = record("record-1", "version-1")
        first = version("version-1", "record-1", "source-1", b"ciphertext-one")
        assert store.append_record(item, source=source, version=first) == Ok(item.record_id)
        correction = version("version-2", "record-1", "source-2", b"ciphertext-two", supersedes="version-1")
        assert store.supersede(item.record_id, correction) == Ok(None)
        history = store.list_versions(item.record_id)
        assert isinstance(history, Ok)
        assert history.value == [first, correction]
        hits = store.query(MemoryQuery(subject_key="owner"))
        assert isinstance(hits, Ok)
        assert hits.value[0].version_id == correction.version_id
    finally:
        store.close()


def test_forget_transactionally_updates_lifecycle_and_query_eligibility(store_path, fixed_clock):
    store = open_store(store_path, fixed_clock)
    try:
        source = system_source("source-1")
        assert store.append_source(source) == Ok(source.source_id)
        item = record("record-1", "version-1")
        assert store.append_record(item, source=source, version=version("version-1", "record-1", "source-1", b"ciphertext")) == Ok(item.record_id)
        assert isinstance(store.query(MemoryQuery()), Ok)
        forgotten = store.forget(ForgetSelector(record_id="record-1"))
        assert forgotten == Ok(None)
        after = store.query(MemoryQuery())
        assert isinstance(after, Ok)
        assert after.value == []
        included = store.query(MemoryQuery(include_forgotten=True))
        assert isinstance(included, Ok)
        assert included.value[0].lifecycle.value == "forgotten"
    finally:
        store.close()


def test_sensitive_plaintext_is_rejected_before_any_row_is_persisted(store_path, fixed_clock):
    store = open_store(store_path, fixed_clock)
    try:
        exchange = Exchange(
            ExchangeId("exchange-1"), SessionId("session-1"), AT,
            user_turn="password=fictional-credential-0001", completed=True, completed_at=AT,
        )
        rejected_exchange = store.append_exchange(exchange)
        assert isinstance(rejected_exchange, Err)
        assert rejected_exchange.error.failure_code is FailureCode.SENSITIVITY
        source = system_source("source-1")
        assert store.append_source(source) == Ok(source.source_id)
        item = record("record-1", "version-1")
        rejected_version = version("version-1", "record-1", "source-1", b"secret=fictional-auth-material-0001")
        rejected_record = store.append_record(item, source=source, version=rejected_version)
        assert isinstance(rejected_record, Err)
        assert rejected_record.error.failure_code is FailureCode.SENSITIVITY
        assert store.connection.execute("SELECT COUNT(*) FROM exchanges").fetchone() == (0,)
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


def test_failed_transaction_rolls_back_source_and_canonical_rows(store_path, fixed_clock):
    store = open_store(store_path, fixed_clock)
    try:
        source = system_source("source-1")
        item = record("record-1", "version-1", topic_source="missing-topic-source")
        result = store.append_record(
            item,
            source=source,
            version=version("version-1", "record-1", "source-1", b"ciphertext"),
        )
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.CONFLICT
        assert store.connection.execute("SELECT COUNT(*) FROM sources").fetchone() == (0,)
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


class FailingSecondaryIndex:
    def upsert(self, _items) -> None:
        raise RuntimeError("index is intentionally unavailable")


def test_secondary_index_failure_keeps_committed_canonical_record(store_path, fixed_clock):
    store = open_store(store_path, fixed_clock, secondary_index=FailingSecondaryIndex())
    try:
        source = system_source("source-1")
        assert store.append_source(source) == Ok(source.source_id)
        item = record("record-1", "version-1")
        result = store.append_record(
            item,
            source=source,
            version=version("version-1", "record-1", "source-1", b"ciphertext"),
        )
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.INDEX
        hits = store.query(MemoryQuery(subject_key="owner"))
        assert isinstance(hits, Ok)
        assert [hit.record_id for hit in hits.value] == [item.record_id]
        assert store.list_versions(item.record_id).value[0].content_digest == "digest-version-1"
    finally:
        store.close()
