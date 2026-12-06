"""Property 11: trace timestamps remain timezone-aware UTC through SQLite replay."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from hypothesis import given, settings, strategies as st

from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.trace.events import EventKind, make_event
from mellow.shared.types import Ok


# These are fixed fictional trace records. Only their timestamp varies.
_FICTIONAL_EVENTS = (
    (EventKind.INPUT_RECEIVED, {"chars": 17, "channel": "eval"}),
    (
        EventKind.CONTEXT_ASSEMBLED,
        {
            "messages": 2,
            "tools_offered": ["fictional_tool"],
            "approx_tokens": 31,
            "budget_tokens": 512,
            "manifest_included": True,
        },
    ),
    (
        EventKind.REPLY_COMPLETED,
        {"finish_reason": "stop", "chars": 42, "chunks": 3},
    ),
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


@st.composite
def aware_timestamps(draw: st.DrawFn) -> datetime:
    """Generate an aware datetime with a valid whole-minute UTC offset."""
    naive = draw(
        st.datetimes(
            min_value=datetime(2020, 1, 1),
            max_value=datetime(2030, 12, 31, 23, 59, 59, 999999),
            timezones=st.none(),
        )
    )
    # The full +/-14-hour range is valid for timezone offsets and includes
    # offsets used by real civil time zones without relying on a host tz database.
    offset_minutes = draw(st.integers(min_value=-14 * 60, max_value=14 * 60))
    return naive.replace(tzinfo=timezone(timedelta(minutes=offset_minutes)))


@given(at=aware_timestamps(), event=st.sampled_from(_FICTIONAL_EVENTS))
@settings(max_examples=100, deadline=None, print_blob=True)
def test_generated_trace_timestamps_replay_as_exact_utc(
    tmp_path: Path,
    at: datetime,
    event: tuple[EventKind, dict[str, object]],
) -> None:
    """**Validates: Requirements 10.4**"""
    kind, data = event
    expected_utc = at.astimezone(UTC)
    built = make_event("timestamp-property", 1, at, kind, data)
    assert isinstance(built, Ok), built
    emitted = built.value

    opened = SqliteTraceStore.open(
        tmp_path / f"timestamps-{uuid4().hex}.sqlite3",
        _FixedUtcClock(expected_utc),
    )
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        appended = store.append(emitted)
        assert isinstance(appended, Ok), appended
        replayed = store.read_trace("timestamp-property")
        assert isinstance(replayed, Ok), replayed
        assert len(replayed.value) == 1
        actual = replayed.value[0].at

        assert actual.tzinfo is not None
        assert actual.utcoffset() == timedelta(0)
        assert actual == expected_utc
        assert actual.microsecond == expected_utc.microsecond
    finally:
        store.close()


class _FixedUtcClock:
    """Minimal UTC clock required while opening the trace store."""

    def __init__(self, at: datetime) -> None:
        self._at = at

    def now_utc(self) -> datetime:
        return self._at
