"""Unit tests for M02 exchange and record orchestration."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event

from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExtractionJob,
    ExtractionJobId,
    LifecycleState,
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
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FakeStore:
    def __init__(self) -> None:
        self.exchanges: list[Exchange] = []
        self.jobs: list[ExtractionJob] = []
        self.sources: list[MemorySource] = []
        self.records: list[MemoryRecord] = []
        self.versions: dict[RecordId, list[MemoryVersion]] = {}

    def append_exchange(self, exchange: Exchange):
        self.exchanges.append(exchange)
        return Ok(exchange.exchange_id)

    def append_source(self, source: MemorySource):
        self.sources.append(source)
        return Ok(source.source_id)

    def enqueue_extraction(self, exchange_id, job_id, queued_at):
        job = ExtractionJob(job_id, exchange_id, LifecycleState.QUEUED, 0, queued_at, queued_at)
        self.jobs.append(job)
        return Ok(job)

    def append_record(self, record, *, source=None, version=None):
        if source is not None:
            self.sources.append(source)
        self.records.append(record)
        first = version or MemoryVersion(
            record.current_version_id,
            record.record_id,
            record.source_id,
            f"digest-{record.current_version_id}",
            record.created_at,
        )
        self.versions[record.record_id] = [first]
        return Ok(record.record_id)

    def supersede(self, record_id, version):
        self.versions[record_id].append(version)
        return Ok(None)

    def list_versions(self, record_id):
        return Ok(list(self.versions[record_id]))


class FixedClock:
    def now_utc(self):
        return AT


class BlockingExtractor:
    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()

    def extract(self, _exchange):
        self.started.set()
        self.release.wait(timeout=2)
        return []


class FailingExtractor:
    def extract(self, _exchange):
        raise RuntimeError("extractor detail must stay isolated")


def exchange(*, private: bool = False) -> Exchange:
    return Exchange(
        ExchangeId("exchange-1"),
        SessionId("session-1"),
        AT,
        user_turn="I like ambient music",
        assistant_turn="I will remember that",
        private_mode=private,
        completed=True,
        completed_at=AT,
    )


def make_record() -> MemoryRecord:
    return MemoryRecord(
        RecordId("record-1"),
        "owner",
        "preference",
        MemoryVersionId("version-1"),
        SourceId("source-1"),
        SensitivityClass.NORMAL,
        TopicState("music", False, SourceId("source-1"), AT),
        AT,
        AT,
    )


def test_private_completion_skips_exchange_and_extraction_persistence() -> None:
    store = FakeStore()
    service = MemoryService(store, FixedClock())

    result = service.complete_exchange(exchange(private=True))

    assert result == Ok(ExchangeId("exchange-1"))
    assert store.exchanges == []
    assert store.jobs == []
    assert service.last_dispatch.queued is False


def test_non_private_completion_returns_before_background_extraction_finishes() -> None:
    store = FakeStore()
    extractor = BlockingExtractor()
    with ThreadPoolExecutor(max_workers=1) as executor:
        service = MemoryService(store, FixedClock(), extractor=extractor, executor=executor)
        result = service.complete_exchange(exchange())
        assert result == Ok(ExchangeId("exchange-1"))
        assert extractor.started.wait(timeout=1)
        assert service.last_dispatch.queued is True
        assert service.last_dispatch.dispatched is True
        extractor.release.set()


def test_extraction_failure_isolated_after_reply_completion() -> None:
    store = FakeStore()
    with ThreadPoolExecutor(max_workers=1) as executor:
        service = MemoryService(store, FixedClock(), extractor=FailingExtractor(), executor=executor)
        result = service.complete_exchange(exchange())
        assert result == Ok(ExchangeId("exchange-1"))
        assert service.last_dispatch.queued is True
        assert service.last_dispatch.dispatched is True


def test_service_links_source_appends_supersession_and_inspects_frozen_versions() -> None:
    store = FakeStore()
    service = MemoryService(store, FixedClock())
    source = MemorySource(SourceId("source-1"), SourceKind.SYSTEM, AT, provenance_label="test")
    item = make_record()
    first = MemoryVersion(
        MemoryVersionId("version-1"), RecordId("record-1"), SourceId("source-1"),
        "digest-one", AT, b"ciphertext-one", author=VersionAuthor.OWNER,
    )
    correction = MemoryVersion(
        MemoryVersionId("version-2"), RecordId("record-1"), SourceId("source-1"),
        "digest-two", AT, b"ciphertext-two", MemoryVersionId("version-1"), VersionAuthor.OWNER,
    )

    assert service.append_source(source) == Ok(source.source_id)
    assert service.append_record(item, source=source, version=first) == Ok(item.record_id)
    assert service.supersede(item.record_id, correction) == Ok(None)
    inspected = service.inspect_versions(item.record_id)

    assert isinstance(inspected, Ok)
    assert inspected.value == [first, correction]
    assert inspected.value[0].content_digest == "digest-one"
    assert store.sources[0] == source


def test_extraction_worker_hook_appends_records_with_exchange_source() -> None:
    store = FakeStore()
    item = make_record()

    class Extractor:
        def extract(self, _exchange):
            return [item]

    service = MemoryService(store, FixedClock(), extractor=Extractor())
    result = service.extract_exchange(exchange())

    assert result == Ok(1)
    assert store.sources[-1].source_kind is SourceKind.EXCHANGE
    assert store.sources[-1].exchange_id == ExchangeId("exchange-1")
    assert store.records == [item]
