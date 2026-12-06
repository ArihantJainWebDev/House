"""Property 5: persisted trace replay matches emitted events exactly."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from hypothesis import given, settings, strategies as st

from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import TraceEmitter
from mellow.domain.trace.events import EventKind, JsonValue
from mellow.domain.trace.replay import replay_trace
from mellow.domain.trace.redaction import Redactor
from mellow.shared.types import Ok


class FixedClock:
    """Deterministic UTC clock shared by the store and emitter."""

    def now_utc(self) -> datetime:
        return datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


# Fictional shape-only events keep this property independent of request content.
_FICTIONAL_EVENTS: tuple[tuple[EventKind, dict[str, JsonValue]], ...] = (
    (EventKind.INPUT_RECEIVED, {"chars": 12, "channel": "eval"}),
    (
        EventKind.CONTEXT_ASSEMBLED,
        {
            "messages": 2,
            "tools_offered": ["fictional_tool"],
            "approx_tokens": 24,
            "budget_tokens": 256,
            "manifest_included": True,
        },
    ),
    (
        EventKind.TOOL_INVOKED,
        {"tool": "fictional_tool", "arguments": {"count": 1}, "call_id": "call_1"},
    ),
    (
        EventKind.TOOL_RESULT,
        {
            "tool": "fictional_tool",
            "call_id": "call_1",
            "status": "ok",
            "duration_ms": 2,
            "error_code": None,
        },
    ),
    (EventKind.REPLY_DELTA, {"chars": 5}),
    (EventKind.REPLY_COMPLETED, {"finish_reason": "stop", "chars": 5, "chunks": 1}),
    (
        EventKind.HEALTH_CHANGED,
        {
            "component": "fictional_tool",
            "kind": "tool",
            "from_status": "unknown",
            "to_status": "available",
            "reason": "fictional_check",
        },
    ),
)


@given(events=st.lists(st.sampled_from(_FICTIONAL_EVENTS), min_size=1, max_size=20))
@settings(max_examples=100, deadline=None, print_blob=True)
def test_generated_emitted_trace_replays_identically(
    tmp_path: Path,
    events: list[tuple[EventKind, dict[str, JsonValue]]],
) -> None:
    """**Validates: Requirements 6.5**"""
    path = tmp_path / f"trace-{uuid4().hex}.sqlite3"
    clock = FixedClock()
    opened = SqliteTraceStore.open(path, clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    bus = TraceBus()
    try:
        trace = TraceEmitter(store, bus, Redactor(), clock).begin()
        emitted = []
        for kind, data in events:
            result = trace.emit(kind, data)
            assert isinstance(result, Ok), result
            assert result.value.persisted
            emitted.append(result.value.event)

        replayed = replay_trace(store, trace.trace_id)
        assert isinstance(replayed, Ok), replayed
        assert list(replayed.value.events) == emitted
        assert [event.seq for event in replayed.value.events] == list(range(1, len(events) + 1))
    finally:
        bus.close()
        store.close()
