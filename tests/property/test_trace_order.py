"""Property coverage for Design Property 4: trace events are ordered and well-formed."""
from __future__ import annotations

from datetime import UTC, datetime
from collections.abc import Mapping
from pathlib import Path

from hypothesis import given, strategies as st

from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import TraceEmitter
from mellow.domain.trace.events import EventKind, TraceEvent
from mellow.domain.trace.redaction import Redactor
from mellow.shared.types import Ok


@st.composite
def handled_event_paths(draw: st.DrawFn) -> list[tuple[EventKind, dict[str, object]]]:
    """Generate the valid event shape for a fictional handled request."""
    delta_count = draw(st.integers(min_value=1, max_value=8))
    includes_tool = draw(st.booleans())
    path: list[tuple[EventKind, dict[str, object]]] = [
        (EventKind.INPUT_RECEIVED, {"chars": draw(st.integers(1, 200)), "channel": "chat"}),
        (
            EventKind.CONTEXT_ASSEMBLED,
            {
                "messages": draw(st.integers(1, 10)),
                "tools_offered": ["capability_status"],
                "approx_tokens": draw(st.integers(0, 4_000)),
                "budget_tokens": 4_000,
                "manifest_included": True,
            },
        ),
        (
            EventKind.MODEL_CALL,
            {
                "task": "chat",
                "provider": "local",
                "model": "fictional-scripted",
                "fallback": False,
                "outcome": "completed",
                "error_code": None,
                "retryable": None,
                "latency_ms": draw(st.floats(min_value=0, max_value=1_000, allow_nan=False)),
                "first_event_ms": None,
                "prompt_tokens": None,
                "completion_tokens": None,
                "total_tokens": None,
                "finish_reason": "stop",
            },
        ),
    ]
    if includes_tool:
        path.extend(
            [
                (
                    EventKind.TOOL_INVOKED,
                    {
                        "tool": "capability_status",
                        "arguments": {"detail": True},
                        "call_id": "call_1",
                    },
                ),
                (
                    EventKind.TOOL_RESULT,
                    {
                        "tool": "capability_status",
                        "call_id": "call_1",
                        "status": "ok",
                        "duration_ms": draw(st.floats(min_value=0, max_value=100)),
                        "error_code": None,
                    },
                ),
            ]
        )
    path.extend([(EventKind.REPLY_DELTA, {"chars": 1})] * delta_count)
    path.append(
        (
            EventKind.REPLY_COMPLETED,
            {"finish_reason": "stop", "chars": delta_count, "chunks": delta_count},
        )
    )
    return path


def _emit_path(
    tmp_path: Path,
    fixed_clock: object,
    path: list[tuple[EventKind, dict[str, object]]],
) -> tuple[TraceEvent, ...]:
    opened = SqliteTraceStore.open(tmp_path / "trace.sqlite3", fixed_clock)  # type: ignore[arg-type]
    assert isinstance(opened, Ok), opened
    store = opened.value
    bus = TraceBus()
    try:
        trace = TraceEmitter(store, bus, Redactor(), fixed_clock).begin()  # type: ignore[arg-type]
        emitted: list[TraceEvent] = []
        for kind, data in path:
            result = trace.emit(kind, data)
            assert isinstance(result, Ok), result
            emitted.append(result.value.event)
        stored = store.read_trace(trace.trace_id)
        assert isinstance(stored, Ok), stored
        return stored.value
    finally:
        bus.close()
        store.close()


@given(path=handled_event_paths())
def test_handled_trace_events_are_ordered_and_well_formed(
    tmp_path: Path, fixed_clock: object, path: list[tuple[EventKind, dict[str, object]]]
) -> None:
    """**Validates: Requirements 6.1, 6.2**"""
    events = _emit_path(tmp_path, fixed_clock, path)

    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert all(isinstance(event, TraceEvent) for event in events)
    assert all(event.trace_id == events[0].trace_id for event in events)
    assert all(
        event.trace_id
        and isinstance(event.seq, int)
        and event.seq >= 1
        and isinstance(event.at, datetime)
        and event.kind in EventKind
        and isinstance(event.data, Mapping)
        for event in events
    )
    assert all(event.at.tzinfo is not None and event.at.utcoffset() == UTC.utcoffset(event.at) for event in events)

    kinds = [event.kind for event in events]
    assert kinds[0] is EventKind.INPUT_RECEIVED
    assert kinds[1] is EventKind.CONTEXT_ASSEMBLED
    assert kinds[2] is EventKind.MODEL_CALL
    assert kinds[-1] is EventKind.REPLY_COMPLETED
    assert kinds.index(EventKind.MODEL_CALL) < kinds.index(EventKind.REPLY_DELTA)
    assert all(
        kinds.index(first) < kinds.index(second)
        for first, second in ((EventKind.INPUT_RECEIVED, EventKind.CONTEXT_ASSEMBLED),
                              (EventKind.CONTEXT_ASSEMBLED, EventKind.MODEL_CALL),
                              (EventKind.REPLY_DELTA, EventKind.REPLY_COMPLETED))
    )
    if EventKind.TOOL_INVOKED in kinds:
        assert kinds.index(EventKind.MODEL_CALL) < kinds.index(EventKind.TOOL_INVOKED)
        assert kinds.index(EventKind.TOOL_INVOKED) < kinds.index(EventKind.TOOL_RESULT)
        assert kinds.index(EventKind.TOOL_RESULT) < kinds.index(EventKind.REPLY_DELTA)
