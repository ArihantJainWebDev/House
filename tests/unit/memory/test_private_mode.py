"""Focused Private Mode tests for request and extraction boundaries."""

from __future__ import annotations

from datetime import UTC, datetime

from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExtractionJob,
    LifecycleState,
    MemoryRecord,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    TopicState,
)
from mellow.privacy import PrivateMode, PrivateModeAction, PrivateModeBoundary
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self):
        return AT


class RecordingTraceSink:
    def __init__(self) -> None:
        self.events = []

    def emit(self, event) -> None:
        self.events.append(event)


class RecordingStore:
    def __init__(self) -> None:
        self.exchanges = []
        self.jobs: list[ExtractionJob] = []
        self.records: list[MemoryRecord] = []
        self.append_record_calls = 0

    def append_exchange(self, exchange):
        self.exchanges.append(exchange)
        return Ok(exchange.exchange_id)

    def enqueue_extraction(self, exchange_id, job_id, queued_at):
        job = ExtractionJob(job_id, exchange_id, LifecycleState.QUEUED, 0, queued_at, queued_at)
        self.jobs.append(job)
        return Ok(job)

    def append_record(self, record, *, source=None, version=None):
        self.append_record_calls += 1
        self.records.append(record)
        return Ok(record.record_id)


def make_exchange(session: str = "session-1", *, private: bool = False) -> Exchange:
    return Exchange(
        ExchangeId("exchange-1"),
        SessionId(session),
        AT,
        user_turn="fictional private words",
        assistant_turn="reply",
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


def test_private_mode_transitions_are_session_scoped_and_trace_safe() -> None:
    sink = RecordingTraceSink()
    mode = PrivateMode(sink)
    first, second = SessionId("session-1"), SessionId("session-2")

    assert mode.enable(first).active is True
    assert mode.is_active(first) is True
    assert mode.is_active(second) is False
    assert mode.disable(first).active is False
    assert [event.kind for event in sink.events] == [
        "memory.private_mode",
        "memory.private_mode",
    ]
    assert sink.events[0].data == {
        "session_id": "session-1",
        "active": True,
        "boundary": PrivateModeBoundary.TRANSITION.value,
        "action": PrivateModeAction.ENABLED.value,
    }
    assert all(
        set(event.data) == {"session_id", "active", "boundary", "action"}
        for event in sink.events
    )
    assert "fictional private words" not in repr(sink.events)


def test_active_private_mode_prevents_direct_request_persistence_and_queueing() -> None:
    sink = RecordingTraceSink()
    store = RecordingStore()
    service = MemoryService(store, FixedClock(), trace_sink=sink)
    service.enable_private_mode(SessionId("session-1"))

    result = service.complete_exchange(make_exchange())

    assert result == Ok(ExchangeId("exchange-1"))
    assert store.exchanges == []
    assert store.jobs == []
    assert service.last_dispatch.queued is False
    assert sink.events[-1].data["boundary"] == PrivateModeBoundary.REQUEST.value
    assert sink.events[-1].data["action"] == PrivateModeAction.REQUEST_BLOCKED.value


def test_worker_side_defense_rejects_private_exchange_before_extractor() -> None:
    store = RecordingStore()
    calls = []

    class Extractor:
        def extract(self, _exchange):
            calls.append(True)
            return [make_record()]

    service = MemoryService(store, FixedClock(), extractor=Extractor())

    result = service.extract_exchange(make_exchange(private=True))

    assert result == Ok(0)
    assert calls == []
    assert store.append_record_calls == 0
    assert store.records == []


def test_worker_rechecks_session_mode_before_derived_records() -> None:
    store = RecordingStore()
    sink = RecordingTraceSink()
    mode = PrivateMode(sink)

    class Extractor:
        def extract(self, exchange):
            mode.enable(exchange.session_id)
            return [make_record()]

    service = MemoryService(store, FixedClock(), extractor=Extractor(), private_mode=mode)

    result = service.extract_exchange(make_exchange())

    assert result == Ok(0)
    assert store.append_record_calls == 0
    assert sink.events[-1].data["boundary"] == PrivateModeBoundary.EXTRACTION.value
    assert sink.events[-1].data["action"] == PrivateModeAction.EXTRACTION_BLOCKED.value
