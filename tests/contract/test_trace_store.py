"""Contract suite for the ``TraceStore`` port (task 3.3, checkpoint CP2).

Every case runs against every implementation: ``SqliteTraceStore`` on a
temporary file and a small in-memory fake defined here. Cases only use the port
(``append``, ``read_trace``, ``list_traces``) and the error codes in
``mellow.domain.trace.store``, so a new implementation needs one new entry in
``DRIVERS``.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import pytest

from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.trace.events import EventKind, TraceEvent, make_event
from mellow.domain.trace.store import (
    DUPLICATE_SEQUENCE,
    INVALID_LIMIT,
    NOT_FOUND,
    TraceNotFound,
    TraceStore,
    TraceStoreError,
    TraceSummary,
)
from mellow.shared.clock import Clock
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

T0 = datetime(2025, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)

DATA: dict[EventKind, dict[str, object]] = {
    EventKind.INPUT_RECEIVED: {"chars": 42, "channel": "chat"},
    EventKind.CONTEXT_ASSEMBLED: {
        "messages": 3,
        "tools_offered": ["capability_status", "screen"],
        "approx_tokens": 420,
        "budget_tokens": 8000,
        "manifest_included": True,
    },
    EventKind.MODEL_CALL: {
        "task": "chat",
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "fallback": False,
        "outcome": "completed",
        "error_code": None,
        "retryable": None,
        "latency_ms": 123.5,
        "first_event_ms": 40,
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "finish_reason": "stop",
    },
    EventKind.TOOL_INVOKED: {
        "tool": "capability_status",
        "arguments": {"detail": True, "names": ["a", "b"], "nested": {"n": 1.5, "z": None}},
        "call_id": "call_abc123",
    },
    EventKind.TOOL_RESULT: {
        "tool": "capability_status",
        "call_id": "call_abc123",
        "status": "ok",
        "duration_ms": 3,
        "error_code": None,
    },
    EventKind.REPLY_DELTA: {"chars": 4},
    EventKind.REPLY_COMPLETED: {"finish_reason": "stop", "chars": 90, "chunks": 7},
    EventKind.REPLY_INCOMPLETE: {
        "reason": "error",
        "chars": 10,
        "chunks": 2,
        "error_code": "timeout",
    },
    EventKind.MEMORY_SENSITIVITY: {
        "category": "credentials",
        "route": "local",
        "redacted": True,
    },
    EventKind.HEALTH_CHANGED: {
        "component": "groq",
        "kind": "provider",
        "from_status": "available",
        "to_status": "unavailable",
        "reason": "rate_limited",
    },
}


def ev(trace: str, seq: int, kind: EventKind = EventKind.REPLY_DELTA, at: datetime = T0) -> TraceEvent:
    result = make_event(trace, seq, at, kind, DATA[kind])
    assert isinstance(result, Ok)
    return result.value


def ok[T](result: Result[T, MellowError]) -> T:
    assert isinstance(result, Ok), result
    return result.value


def err_code(result: Result[object, MellowError]) -> str:
    assert isinstance(result, Err), result
    assert isinstance(result.error, TraceStoreError)
    return result.error.code


# --- implementations --------------------------------------------------------


class InMemoryTraceStore:
    """A tiny fake that follows the port's documented behaviour."""

    def __init__(self) -> None:
        self._events: dict[str, dict[int, TraceEvent]] = {}
        self._meta: dict[str, tuple[datetime, str | None]] = {}

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        trace = str(event.trace_id)
        if event.seq in self._events.get(trace, {}):
            return Err(TraceStoreError("duplicate", code=DUPLICATE_SEQUENCE))
        if trace not in self._events:
            summary = None
            if event.kind is EventKind.INPUT_RECEIVED:
                summary = f"{event.data['channel']}, {event.data['chars']} chars"
            self._events[trace] = {}
            self._meta[trace] = (event.at, summary)
        self._events[trace][event.seq] = event
        return Ok(None)

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        found = self._events.get(str(trace_id))
        if found is None:
            return Err(TraceNotFound("No trace with that id is stored."))
        return Ok(tuple(found[s] for s in sorted(found)))

    def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
        if isinstance(limit, bool) or not 1 <= limit <= 1000:
            return Err(TraceStoreError("bad limit", code=INVALID_LIMIT))
        rows = sorted(self._meta.items(), key=lambda kv: (kv[1][0], kv[0]), reverse=True)
        return Ok(
            tuple(
                TraceSummary(TraceId(t), at, len(self._events[t]), summary)
                for t, (at, summary) in rows[:limit]
            )
        )


class Driver(Protocol):
    def open(self, tmp_path: Path, clock: Clock) -> Iterator[TraceStore]: ...


class SqliteDriver:
    @contextmanager
    def open(self, tmp_path: Path, clock: Clock) -> Iterator[TraceStore]:
        with ok(SqliteTraceStore.open(tmp_path / "contract.sqlite3", clock)) as store:
            yield store


class FakeDriver:
    @contextmanager
    def open(self, tmp_path: Path, clock: Clock) -> Iterator[TraceStore]:
        yield InMemoryTraceStore()


DRIVERS: Mapping[str, Driver] = {"sqlite": SqliteDriver(), "in_memory_fake": FakeDriver()}  # type: ignore[assignment]


@pytest.fixture(params=sorted(DRIVERS))
def store(request: pytest.FixtureRequest, tmp_path: Path, fixed_clock: Clock) -> Iterator[TraceStore]:
    with DRIVERS[request.param].open(tmp_path, fixed_clock) as opened:  # type: ignore[attr-defined]
        yield opened


# --- cases ------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(EventKind))
def test_every_event_kind_round_trips_exactly(store: TraceStore, kind: EventKind) -> None:
    event = ev("trace-a", 1, kind)
    ok(store.append(event))
    [back] = ok(store.read_trace(TraceId("trace-a")))
    assert back == event
    assert back.at == T0 and back.at.utcoffset() == timedelta(0)
    assert back.at.microsecond == 123456
    assert dict(back.data) == dict(event.data)


def test_events_come_back_sorted_by_seq_when_appended_out_of_order(store: TraceStore) -> None:
    for seq in (3, 1, 4, 2):
        ok(store.append(ev("trace-a", seq)))
    assert [e.seq for e in ok(store.read_trace(TraceId("trace-a")))] == [1, 2, 3, 4]


def test_duplicate_sequence_is_an_error_and_changes_nothing(store: TraceStore) -> None:
    first = ev("trace-a", 1, EventKind.INPUT_RECEIVED)
    ok(store.append(first))
    other = ev("trace-a", 1, EventKind.REPLY_DELTA, at=T0 + timedelta(seconds=5))
    assert err_code(store.append(other)) == DUPLICATE_SEQUENCE
    assert ok(store.read_trace(TraceId("trace-a"))) == (first,)
    [summary] = ok(store.list_traces())
    assert summary.event_count == 1


def test_unknown_trace_is_a_typed_not_found(store: TraceStore) -> None:
    result = store.read_trace(TraceId("nope"))
    assert isinstance(result, Err)
    assert isinstance(result.error, TraceNotFound)
    assert result.error.code == NOT_FOUND


def test_traces_are_independent(store: TraceStore) -> None:
    ok(store.append(ev("trace-a", 1)))
    ok(store.append(ev("trace-b", 1)))
    ok(store.append(ev("trace-b", 2)))
    assert len(ok(store.read_trace(TraceId("trace-a")))) == 1
    assert len(ok(store.read_trace(TraceId("trace-b")))) == 2


def test_list_traces_is_newest_first_with_counts_and_shape_only_summary(store: TraceStore) -> None:
    ok(store.append(ev("old", 1, EventKind.INPUT_RECEIVED, at=T0)))
    ok(store.append(ev("old", 2, at=T0 + timedelta(seconds=1))))
    ok(store.append(ev("new", 1, EventKind.INPUT_RECEIVED, at=T0 + timedelta(minutes=1))))
    ok(store.append(ev("mid", 1, EventKind.REPLY_DELTA, at=T0 + timedelta(seconds=30))))
    listed = ok(store.list_traces())
    assert [s.trace_id for s in listed] == ["new", "mid", "old"]
    assert [s.event_count for s in listed] == [1, 1, 2]
    assert [s.request_summary for s in listed] == ["chat, 42 chars", None, "chat, 42 chars"]
    assert listed[2].started_at == T0
    assert [s.trace_id for s in ok(store.list_traces(limit=2))] == ["new", "mid"]


@pytest.mark.parametrize("limit", [0, -1, 1001, True])
def test_list_traces_rejects_a_bad_limit(store: TraceStore, limit: int) -> None:
    assert err_code(store.list_traces(limit=limit)) == INVALID_LIMIT


def test_list_traces_on_an_empty_store_is_empty(store: TraceStore) -> None:
    assert ok(store.list_traces()) == ()
