"""SQLite integration coverage for MemoryService completion and history."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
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
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self):
        return AT


def open_store(path: Path):
    result = SqliteMemoryStore.open(path, FixedClock())
    assert isinstance(result, Ok), result
    return result.value


def test_non_private_completion_durably_enqueues_extraction(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock())
        completed = Exchange(
            ExchangeId("exchange-1"), SessionId("session-1"), AT,
            user_turn="I like ambient music", assistant_turn="Noted",
            completed=True, completed_at=AT,
        )

        assert service.complete_exchange(completed) == Ok(completed.exchange_id)
        row = store.connection.execute(
            "SELECT exchange_id, status, attempt_count FROM extraction_jobs"
        ).fetchone()
        assert row == ("exchange-1", "queued", 0)
        assert service.last_dispatch.queued is True
    finally:
        store.close()


def test_service_appends_source_record_correction_and_inspects_history(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock())
        source = MemorySource(
            SourceId("source-1"), SourceKind.SYSTEM, AT, provenance_label="owner correction"
        )
        item = MemoryRecord(
            RecordId("record-1"), "owner", "preference", MemoryVersionId("version-1"),
            SourceId("source-1"), SensitivityClass.NORMAL,
            TopicState("music", False, SourceId("source-1"), AT), AT, AT,
        )
        first = MemoryVersion(
            MemoryVersionId("version-1"), RecordId("record-1"), SourceId("source-1"),
            "digest-one", AT, b"ciphertext-one", author=VersionAuthor.OWNER,
        )
        correction = MemoryVersion(
            MemoryVersionId("version-2"), RecordId("record-1"), SourceId("source-1"),
            "digest-two", AT, b"ciphertext-two", MemoryVersionId("version-1"), VersionAuthor.OWNER,
        )

        assert service.append_record(item, source=source, version=first) == Ok(item.record_id)
        assert service.supersede(item.record_id, correction) == Ok(None)
        inspected = service.inspect_versions(item.record_id)

        assert isinstance(inspected, Ok)
        assert inspected.value == [first, correction]
        assert inspected.value[0] != inspected.value[1]
        assert store.connection.execute(
            "SELECT source_id FROM memory_records WHERE record_id = ?", ("record-1",)
        ).fetchone() == ("source-1",)
        assert store.connection.execute(
            "SELECT COUNT(*) FROM memory_versions WHERE record_id = ?", ("record-1",)
        ).fetchone() == (2,)
    finally:
        store.close()


def test_private_completion_creates_no_exchange_or_job(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock())
        private = Exchange(
            ExchangeId("private-exchange"), SessionId("session-1"), AT,
            user_turn="do not keep this", completed=True, completed_at=AT, private_mode=True,
        )

        assert service.complete_exchange(private) == Ok(private.exchange_id)
        assert store.connection.execute("SELECT COUNT(*) FROM exchanges").fetchone() == (0,)
        assert store.connection.execute("SELECT COUNT(*) FROM extraction_jobs").fetchone() == (0,)
    finally:
        store.close()
