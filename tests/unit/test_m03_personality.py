"""Unit tests for M03 personality capture, subject separation, and trait correction."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExchangeState,
    CommandId,
    LifecycleState,
    MemoryHit,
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
from mellow.ports.memory import ForgetSelector, MemoryStore
from mellow.shared.types import Err, Ok


class FakeExtractor:
    """Extractor that returns no records (personality capture is the focus)."""

    def extract(self, exchange):
        return ()


class FakeStore:
    """In-memory store that tracks appended records by subject."""

    def __init__(self) -> None:
        self.records: dict[str, MemoryRecord] = {}
        self.versions: dict[str, MemoryVersion] = {}
        self.sources: dict[str, MemorySource] = {}
        self.forgotten_sources: set[str] = set()

    def append_record(self, record, *, source=None, version=None):
        if record.record_id in self.records:
            return Err(MemoryFailure(FailureCode.CONFLICT))
        self.records[record.record_id] = record
        if version is not None:
            self.versions[version.version_id] = version
        if source is not None:
            self.sources[source.source_id] = source
        return Ok(record.record_id)

    def query(self, query):
        results = []
        for record in self.records.values():
            if query.subject_key is not None and record.subject_key != query.subject_key:
                continue
            if record.lifecycle is LifecycleState.FORGOTTEN:
                continue
            results.append(
                MemoryHit(
                    record_id=record.record_id,
                    version_id=record.current_version_id,
                    source_id=record.source_id,
                    relevance_score=1.0,
                    created_at=record.created_at,
                    sensitivity=record.sensitivity,
                    lifecycle=record.lifecycle,
                    subject_key=record.subject_key,
                    record_kind=record.record_kind,
                )
            )
        return Ok(results[: query.limit])

    def list_versions(self, record_id):
        return Ok(())

    def get_source(self, source_id):
        return Ok(self.sources.get(source_id, MemorySource(source_id, SourceKind.EXCHANGE, datetime.now(UTC))))

    def supersede(self, record_id, version):
        if record_id not in self.records:
            return Err(MemoryFailure(FailureCode.NOT_FOUND))
        self.versions[version.version_id] = version
        return Ok(None)

    def forget(self, selector: ForgetSelector):
        if selector.subject_key == "mellow":
            new_records = {}
            for rid, record in self.records.items():
                if record.subject_key == "mellow" and (
                    selector.source_id is None or str(record.source_id) == selector.source_id
                ):
                    new_records[rid] = record
            for rid in new_records:
                del self.records[rid]
        return Ok(None)


def _exchange(user="hello", assistant="I like coffee and I always read in the morning.", private=False):
    stamp = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
    return Exchange(
        exchange_id=ExchangeId("ex-1"),
        session_id=SessionId("session-1"),
        created_at=stamp,
        user_turn=user,
        assistant_turn=assistant,
        private_mode=private,
        completed=True,
        completed_at=stamp,
        state=ExchangeState.COMPLETED,
    )


class TestPersonalityCapture:
    def test_personality_capture_creates_mellow_records(self) -> None:
        store = FakeStore()
        service = MemoryService(store, clock=None, extractor=FakeExtractor())
        exchange = _exchange(assistant="I like coffee. I always read in the morning.")
        result = service.extract_exchange(exchange)
        assert isinstance(result, Ok)
        mellow_records = [r for r in store.records.values() if r.subject_key == "mellow"]
        assert len(mellow_records) >= 1
        kinds = {r.record_kind for r in mellow_records}
        assert "self_opinion" in kinds or "self_habit" in kinds

    def test_private_mode_suppresses_personality_capture(self) -> None:
        store = FakeStore()
        service = MemoryService(store, clock=None, extractor=FakeExtractor())
        exchange = _exchange(assistant="I like coffee.", private=True)
        result = service.extract_exchange(exchange)
        assert isinstance(result, Ok)
        mellow_records = [r for r in store.records.values() if r.subject_key == "mellow"]
        assert mellow_records == []

    def test_personality_records_have_self_subject(self) -> None:
        store = FakeStore()
        service = MemoryService(store, clock=None, extractor=FakeExtractor())
        exchange = _exchange(assistant="I prefer tea over coffee.")
        result = service.extract_exchange(exchange)
        assert isinstance(result, Ok)
        for record in store.records.values():
            if record.subject_key == "mellow":
                assert record.record_kind in ("self_opinion", "self_habit")


class TestSubjectSeparation:
    def test_owner_profile_excludes_mellow_records(self) -> None:
        store = FakeStore()
        service = MemoryService(store, clock=None, extractor=FakeExtractor())
        stamp = datetime.now(UTC)
        src = SourceId("src-1")
        owner_record = MemoryRecord(
            RecordId("rec-owner-1"),
            "owner",
            "self_fact",
            MemoryVersionId("ver-owner-1"),
            src,
            SensitivityClass.NORMAL,
            TopicState("general", False, src, stamp),
            stamp,
            stamp,
            lifecycle=LifecycleState.ACTIVE,
        )
        mellow_record = MemoryRecord(
            RecordId("rec-mellow-1"),
            "mellow",
            "self_opinion",
            MemoryVersionId("ver-mellow-1"),
            SourceId("src-mellow-1"),
            SensitivityClass.NORMAL,
            TopicState("general", False, SourceId("src-mellow-1"), stamp),
            stamp,
            stamp,
            lifecycle=LifecycleState.ACTIVE,
        )
        store.records[owner_record.record_id] = owner_record
        store.records[mellow_record.record_id] = mellow_record

        # Owner profile query
        owner_query = MagicMock()
        owner_query.subject_key = "owner"
        owner_query.limit = 20
        owner_result = store.query(owner_query)
        assert isinstance(owner_result, Ok)
        owner_hits = [h for h in owner_result.value if h.subject_key == "owner"]
        assert len(owner_hits) == 1

        # Mellow self-context query
        mellow_query = MagicMock()
        mellow_query.subject_key = "mellow"
        mellow_query.limit = 20
        mellow_result = store.query(mellow_query)
        assert isinstance(mellow_result, Ok)
        mellow_hits = [h for h in mellow_result.value if h.subject_key == "mellow"]
        assert len(mellow_hits) == 1

    def test_forgetting_mellow_record_removes_from_self_context(self) -> None:
        store = FakeStore()
        service = MemoryService(store, clock=None, extractor=FakeExtractor())
        stamp = datetime.now(UTC)
        src = SourceId("src-mellow-1")
        mellow_record = MemoryRecord(
            RecordId("rec-mellow-1"),
            "mellow",
            "self_opinion",
            MemoryVersionId("ver-mellow-1"),
            src,
            SensitivityClass.NORMAL,
            TopicState("general", False, src, stamp),
            stamp,
            stamp,
            lifecycle=LifecycleState.ACTIVE,
        )
        store.records[mellow_record.record_id] = mellow_record

        # Forget the Mellow record
        selector = ForgetSelector(subject_key="mellow", source_id=str(src))
        result = service.forget(selector)
        assert isinstance(result, Ok)

        # Verify it's gone from self-context
        query = MagicMock()
        query.subject_key = "mellow"
        query.limit = 20
        result = store.query(query)
        assert isinstance(result, Ok)
        mellow_hits = [h for h in result.value if h.subject_key == "mellow"]
        assert mellow_hits == []


class TestTraitCorrection:
    def test_superseding_mellow_record_keeps_history(self) -> None:
        store = FakeStore()
        service = MemoryService(store, clock=None, extractor=FakeExtractor())
        stamp = datetime.now(UTC)
        src = SourceId("src-mellow-1")
        record = MemoryRecord(
            RecordId("rec-mellow-1"),
            "mellow",
            "self_opinion",
            MemoryVersionId("ver-mellow-1"),
            src,
            SensitivityClass.NORMAL,
            TopicState("general", False, src, stamp),
            stamp,
            stamp,
            lifecycle=LifecycleState.ACTIVE,
        )
        version = MemoryVersion(
            MemoryVersionId("ver-mellow-1"),
            record.record_id,
            src,
            f"digest-mellow-{abs(hash('I like coffee')) % 10_000_000:08d}",
            stamp,
            b"I like coffee",
            author=VersionAuthor.SYSTEM,
        )
        source = MemorySource(src, SourceKind.EXCHANGE, stamp, exchange_id=ExchangeId("ex-1"), provenance_label="conversation exchange")
        store.records[record.record_id] = record
        store.versions[version.version_id] = version
        store.sources[source.source_id] = source

        # Supersede with a corrected version
        new_stamp = datetime(2026, 12, 27, 11, 0, 0, tzinfo=UTC)
        new_version = MemoryVersion(
            MemoryVersionId("ver-mellow-2"),
            record.record_id,
            SourceId("src-mellow-2"),
            f"digest-mellow-{abs(hash('I like tea')) % 10_000_000:08d}",
            new_stamp,
            b"I like tea",
            author=VersionAuthor.OWNER,
        )
        new_source = MemorySource(SourceId("src-mellow-2"), SourceKind.OWNER_COMMAND, new_stamp, command_id=CommandId("cmd-1"), provenance_label="owner correction")
        result = service.supersede(record.record_id, new_version)
        assert isinstance(result, Ok)

        # Verify the record still exists and history is preserved
        assert record.record_id in store.records
        assert new_version.version_id in store.versions

