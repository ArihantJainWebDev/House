"""Unit tests for trace replay (task 3.5, requirement 6.5)."""
from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.trace.events import EventKind, TraceEvent, make_event
from mellow.domain.trace.replay import (
    OUT_OF_ORDER,
    Replay,
    latest_trace_id,
    replay_equals,
    replay_trace,
)
from mellow.domain.trace.store import NOT_FOUND, READ_FAILED, TraceNotFound, TraceStore, TraceStoreError, TraceSummary
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

T0 = datetime(2025, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)

_DATA: dict[EventKind, dict[str, object]] = {
    EventKind.INPUT_RECEIVED: {"chars": 42, "channel": "chat"},
    EventKind.REPLY_DELTA: {"chars": 4},
    EventKind.REPLY_COMPLETED: {"finish_reason": "stop", "chars": 90, "chunks": 7},
    EventKind.REPLY_INCOMPLETE: {"reason": "error", "chars": 10, "chunks": 2, "error_code": "timeout"},
}


class FixedClock:
    def now_utc(self) -> datetime:
        return T0


def ev(
    trace: str,
    seq: int,
    kind: EventKind = EventKind.REPLY_DELTA,
    at: datetime = T0,
    data: dict[str, object] | None = None,
) -> TraceEvent:
    made = make_event(trace, seq, at, kind, _DATA[kind] if data is None else data)
    assert isinstance(made, Ok), made
    return made.value


class FakeStore:
    """In-memory store that follows the port's documented behaviour."""

    def __init__(self) -> None:
        self._events: dict[str, dict[int, TraceEvent]] = {}

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        self._events.setdefault(str(event.trace_id), {})[event.seq] = event
        return Ok(None)

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        found = self._events.get(str(trace_id))
        if found is None:
            return Err(TraceNotFound("No trace with that id is stored."))
        return Ok(tuple(found[s] for s in sorted(found)))

    def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
        rows = sorted(
            ((min(e.at for e in d.values()), t, len(d)) for t, d in self._events.items()),
            reverse=True,
        )
        return Ok(tuple(TraceSummary(TraceId(t), at, n, None) for at, t, n in rows[:limit]))


class ScriptedStore(FakeStore):
    """A store whose ``read_trace`` answers with a canned result."""

    def __init__(self, answer: Result[tuple[TraceEvent, ...], MellowError]) -> None:
        super().__init__()
        self._answer = answer

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        return self._answer


@contextmanager
def _sqlite(tmp_path: Path) -> Iterator[TraceStore]:
    opened = SqliteTraceStore.open(tmp_path / "replay.sqlite3", FixedClock())
    assert isinstance(opened, Ok), opened
    with opened.value as store:
        yield store


@pytest.fixture(params=["sqlite", "fake"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[TraceStore]:
    if request.param == "sqlite":
        with _sqlite(tmp_path) as opened:
            yield opened
    else:
        yield FakeStore()


def fill(store: TraceStore, events: list[TraceEvent]) -> None:
    for event in events:
        assert isinstance(store.append(event), Ok)


def replay_of(store: TraceStore, trace: str) -> Replay:
    result = replay_trace(store, TraceId(trace))
    assert isinstance(result, Ok), result
    return result.value


# --- ordering and round trip ------------------------------------------------


def test_replay_returns_stored_events_in_seq_order(store: TraceStore) -> None:
    stored = [
        ev("t1", 1, EventKind.INPUT_RECEIVED),
        ev("t1", 2),
        ev("t1", 3),
        ev("t1", 4, EventKind.REPLY_COMPLETED),
    ]
    fill(store, [stored[2], stored[0], stored[3], stored[1]])
    replay = replay_of(store, "t1")
    assert replay.trace_id == TraceId("t1")
    assert replay.events == tuple(stored)
    assert [e.seq for e in replay.events] == [1, 2, 3, 4]
    assert replay.kinds == tuple(e.kind for e in stored)


def test_contiguous_trace_with_terminal(store: TraceStore) -> None:
    fill(store, [ev("t1", 1, EventKind.INPUT_RECEIVED), ev("t1", 2, EventKind.REPLY_COMPLETED)])
    replay = replay_of(store, "t1")
    assert (replay.first_seq, replay.last_seq) == (1, 2)
    assert replay.is_contiguous is True
    assert replay.gaps == ()
    assert replay.has_terminal is True


def test_incomplete_reply_counts_as_terminal(store: TraceStore) -> None:
    fill(store, [ev("t1", 1, EventKind.INPUT_RECEIVED), ev("t1", 2, EventKind.REPLY_INCOMPLETE)])
    assert replay_of(store, "t1").has_terminal is True


def test_trace_without_terminal(store: TraceStore) -> None:
    fill(store, [ev("t1", 1, EventKind.INPUT_RECEIVED), ev("t1", 2)])
    replay = replay_of(store, "t1")
    assert replay.has_terminal is False
    assert replay.is_contiguous is True


def test_gap_is_reported_not_an_error(store: TraceStore) -> None:
    fill(store, [ev("t1", 1, EventKind.INPUT_RECEIVED), ev("t1", 2), ev("t1", 4)])
    replay = replay_of(store, "t1")
    assert replay.is_contiguous is False
    assert replay.gaps == (3,)
    assert (replay.first_seq, replay.last_seq) == (1, 4)


def test_trace_not_starting_at_one_is_not_contiguous(store: TraceStore) -> None:
    fill(store, [ev("t1", 3), ev("t1", 4)])
    replay = replay_of(store, "t1")
    assert replay.is_contiguous is False
    assert replay.gaps == (1, 2)


def test_huge_seq_gap_list_is_capped() -> None:
    fake = FakeStore()
    fill(fake, [ev("t1", 1), ev("t1", 10**9)])
    replay = replay_of(fake, "t1")
    assert replay.is_contiguous is False
    assert len(replay.gaps) == 1000
    assert replay.gaps[0] == 2


# --- failures ---------------------------------------------------------------


def test_unknown_trace_is_typed_not_found(store: TraceStore) -> None:
    result = replay_trace(store, TraceId("nope"))
    assert isinstance(result, Err)
    assert isinstance(result.error, TraceNotFound)
    assert result.error.code == NOT_FOUND


def test_not_found_is_passed_through_unchanged() -> None:
    original = TraceNotFound("No trace with that id is stored.")
    result = replay_trace(ScriptedStore(Err(original)), TraceId("x"))
    assert isinstance(result, Err)
    assert result.error is original


def test_empty_read_is_treated_as_not_found() -> None:
    result = replay_trace(ScriptedStore(Ok(())), TraceId("x"))
    assert isinstance(result, Err)
    assert isinstance(result.error, TraceNotFound)
    assert result.error.code == NOT_FOUND


def test_other_store_error_is_passed_through_unchanged() -> None:
    original = TraceStoreError("Reading the trace failed.", code=READ_FAILED)
    result = replay_trace(ScriptedStore(Err(original)), TraceId("x"))
    assert isinstance(result, Err)
    assert result.error is original


@pytest.mark.parametrize("order", [(2, 1), (1, 3, 2), (1, 1, 2)])
def test_out_of_order_or_duplicate_seq_is_a_store_bug(order: tuple[int, ...]) -> None:
    secret = "sk-" + "".join(["planted", "-", "secret", "-", "value"])
    events = tuple(
        ev("t1", seq, EventKind.TOOL_INVOKED, data={"tool": "t", "arguments": {"k": secret}, "call_id": "c1"})
        for seq in order
    )
    result = replay_trace(ScriptedStore(Ok(events)), TraceId("t1"))
    assert isinstance(result, Err)
    assert result.error.code == OUT_OF_ORDER
    assert secret not in str(result.error)
    assert secret not in repr(result.error)
    assert secret not in repr(result.error.args)


# --- latest_trace_id --------------------------------------------------------


def test_latest_trace_id_on_empty_store_is_none(store: TraceStore) -> None:
    result = latest_trace_id(store)
    assert isinstance(result, Ok)
    assert result.value is None


def test_latest_trace_id_is_the_newest(store: TraceStore) -> None:
    fill(store, [ev("old", 1, at=T0), ev("new", 1, at=T0 + timedelta(seconds=30)), ev("mid", 1, at=T0 + timedelta(seconds=10))])
    result = latest_trace_id(store)
    assert isinstance(result, Ok)
    assert result.value == TraceId("new")


def test_latest_trace_id_passes_store_errors_through() -> None:
    class Broken(FakeStore):
        def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
            return Err(TraceStoreError("Reading failed.", code=READ_FAILED))

    result = latest_trace_id(Broken())
    assert isinstance(result, Err)
    assert result.error.code == READ_FAILED


# --- replay_equals ----------------------------------------------------------


def test_replay_equals_exact_and_not_otherwise() -> None:
    fake = FakeStore()
    emitted = [ev("t1", 1, EventKind.INPUT_RECEIVED), ev("t1", 2), ev("t1", 3, EventKind.REPLY_COMPLETED)]
    fill(fake, emitted)
    replay = replay_of(fake, "t1")
    assert replay_equals(emitted, replay) is True
    assert replay_equals(tuple(emitted), replay) is True
    assert replay_equals(emitted[:2], replay) is False
    assert replay_equals([*emitted, ev("t1", 4)], replay) is False
    assert replay_equals([emitted[1], emitted[0], emitted[2]], replay) is False
    altered = [emitted[0], ev("t1", 2, data={"chars": 5}), emitted[2]]
    assert replay_equals(altered, replay) is False


# --- immutability -----------------------------------------------------------


def test_replay_is_immutable() -> None:
    fake = FakeStore()
    fill(fake, [ev("t1", 1)])
    replay = replay_of(fake, "t1")
    with pytest.raises(dataclasses.FrozenInstanceError):
        replay.first_seq = 9  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        replay.extra = 1  # type: ignore[attr-defined]
    assert not hasattr(replay, "extra")
    assert replay.first_seq == 1
