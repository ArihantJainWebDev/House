"""Trace flow, end to end (task 3.6, CP2; requirements 6.1, 6.4, 6.5, 6.6).

Where ``test_trace_pipeline.py`` checks one wiring fact per test, this file plays
whole synthetic requests through the REAL ``SqliteTraceStore`` (on ``tmp_path``),
``TraceBus``, ``Redactor`` and ``TraceEmitter`` and asserts what must hold across
the live stream, the stored rows and the replay together:

1. one request persists, streams live and replays identically;
2. a planted secret appears on no surface;
3. a subscriber that leaves mid-stream (cancelled, closed, or abandoned and
   overflowing) never affects the emitter;
4. a trace left without a terminal event after a "crash" stays readable;
5. interleaved requests keep independent, contiguous traces;
6. a store failure during a request leaves a visible gap but no safe-code leak;
7. a closed bus does not break the emitter.

Everything is offline and deterministic. Coordination uses ``asyncio.Event`` and
``await asyncio.sleep(0)`` only; there are no wall-clock waits other than the
generous ``GUARD_SECONDS`` timeout that turns a hang into a failure. Fake
secrets are assembled at run time so the repository secret scan stays clean.
Stores are closed before ``tmp_path`` goes away (Windows file locks).
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from mellow.adapters.provider_fake import Script, ScriptedChatModel, text_reply
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.trace.bus import TraceBus, TraceSubscription
from mellow.domain.trace.emitter import (
    ContextTraceRecorder,
    EmitOutcome,
    RequestTrace,
    TraceEmitter,
    trace_scope,
)
from mellow.domain.trace.events import (
    INVALID_CODE,
    EventKind,
    JsonValue,
    TraceEvent,
    event_to_json_dict,
)
from mellow.domain.trace.redaction import Redactor, contains_secret_shape
from mellow.domain.trace.replay import Replay, replay_equals, replay_trace
from mellow.domain.trace.store import (
    STORE_BUSY,
    WRITE_FAILED,
    TraceStore,
    TraceStoreError,
    TraceSummary,
)
from mellow.ports.chat_model import (
    ChatModel,
    Message,
    ModelRef,
    ModelRequest,
    ModelTask,
    UsageReport,
)
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

GUARD_SECONDS = 30
T0 = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)
GROQ = ModelRef("groq", "g-model")

Checkpoint = Callable[[str], Awaitable[None]]


# --- shared helpers ---------------------------------------------------------


class SteppingClock:
    """Each ``now_utc()`` is one millisecond after the previous call. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._n = 0

    def now_utc(self) -> datetime:
        with self._lock:
            self._n += 1
            return T0 + timedelta(milliseconds=self._n)


@dataclass(frozen=True, slots=True)
class Rig:
    emitter: TraceEmitter
    store: SqliteTraceStore
    bus: TraceBus
    path: Path
    clock: SteppingClock


def open_store(path: Path, clock: SteppingClock) -> SqliteTraceStore:
    opened = SqliteTraceStore.open(path, clock)
    assert isinstance(opened, Ok), opened
    return opened.value


@contextmanager
def rig(
    tmp_path: Path,
    redactor: Redactor | None = None,
    wrap: Callable[[SqliteTraceStore], TraceStore] | None = None,
) -> Iterator[Rig]:
    """Real store, bus, redactor and emitter. ``wrap`` puts a double in front of the store."""
    clock = SteppingClock()
    path = tmp_path / "trace.sqlite3"
    store = open_store(path, clock)
    bus = TraceBus()
    try:
        emit_to: TraceStore = store if wrap is None else wrap(store)
        emitter = TraceEmitter(emit_to, bus, Redactor() if redactor is None else redactor, clock)
        yield Rig(emitter, store, bus, path, clock)
    finally:
        bus.close()
        store.close()


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run ``coro`` on a fresh loop; a hang becomes a ``TimeoutError`` instead of a stuck suite."""
    return asyncio.run(asyncio.wait_for(coro, GUARD_SECONDS))


def make_layer(*scripts: Script) -> tuple[ProviderLayer, ContextTraceRecorder]:
    """A real ``ProviderLayer`` over a scripted model, reporting through a real recorder."""
    models: dict[ModelRef, ChatModel] = {
        GROQ: ScriptedChatModel(list(scripts), provider="groq", model="g-model")
    }
    recorder = ContextTraceRecorder()
    layer = ProviderLayer({ModelTask.CHAT: [GROQ]}, models.get, SteppingClock(), recorder)
    return layer, recorder


def model_script(*chunks: str) -> Script:
    return text_reply(*(chunks or ("one", "two")), usage=UsageReport(3, 4, 7))


def emit_ok(trace: RequestTrace, kind: EventKind, data: Mapping[str, JsonValue]) -> EmitOutcome:
    result = trace.emit(kind, data)
    assert isinstance(result, Ok), result
    return result.value


def expected_kinds(deltas: int, *, finish: bool = True) -> list[EventKind]:
    kinds = [
        EventKind.INPUT_RECEIVED,
        EventKind.CONTEXT_ASSEMBLED,
        EventKind.MODEL_CALL,
        EventKind.TOOL_INVOKED,
        EventKind.TOOL_RESULT,
        *([EventKind.REPLY_DELTA] * deltas),
    ]
    return kinds + [EventKind.REPLY_COMPLETED] if finish else kinds


async def play_request(
    trace: RequestTrace,
    layer: ProviderLayer,
    *,
    deltas: int = 3,
    finish: bool = True,
    tool_arguments: Mapping[str, JsonValue] | None = None,
    checkpoint: Checkpoint | None = None,
) -> list[EmitOutcome]:
    """A realistic request. Returns the outcomes of the events it emitted by hand.

    The ``model.call`` event is NOT emitted here: it reaches the trace through the
    ``ProviderLayer`` and ``ContextTraceRecorder``, so it is not in the returned list.
    ``checkpoint(label)`` runs after each stage, after the task has yielded once so
    live subscribers get a turn.
    """
    outcomes: list[EmitOutcome] = []

    async def stage(label: str) -> None:
        await asyncio.sleep(0)
        if checkpoint is not None:
            await checkpoint(label)

    with trace_scope(trace):
        outcomes.append(emit_ok(trace, EventKind.INPUT_RECEIVED, {"chars": 5, "channel": "chat"}))
        await stage("input")
        outcomes.append(
            emit_ok(
                trace,
                EventKind.CONTEXT_ASSEMBLED,
                {
                    "messages": 2,
                    "tools_offered": ["capability_status"],
                    "approx_tokens": 120,
                    "budget_tokens": 4000,
                    "manifest_included": True,
                },
            )
        )
        await stage("context")
        request = ModelRequest(task=ModelTask.CHAT, messages=(Message("user", "hi"),))
        async for _event in layer.stream(request):
            pass
        await stage("model")
        outcomes.append(
            emit_ok(
                trace,
                EventKind.TOOL_INVOKED,
                {
                    "tool": "capability_status",
                    "arguments": {"topic": "weather"} if tool_arguments is None else tool_arguments,
                    "call_id": "call_1",
                },
            )
        )
        await stage("tool.invoked")
        outcomes.append(
            emit_ok(
                trace,
                EventKind.TOOL_RESULT,
                {
                    "tool": "capability_status",
                    "call_id": "call_1",
                    "status": "ok",
                    "duration_ms": 3,
                    "error_code": None,
                },
            )
        )
        await stage("tool.result")
        for _ in range(deltas):
            outcomes.append(emit_ok(trace, EventKind.REPLY_DELTA, {"chars": 4}))
            await stage("delta")
        if finish:
            outcomes.append(
                emit_ok(
                    trace,
                    EventKind.REPLY_COMPLETED,
                    {"finish_reason": "stop", "chars": 4 * deltas, "chunks": deltas},
                )
            )
            await stage("completed")
    return outcomes


async def drain(sub: TraceSubscription) -> list[TraceEvent]:
    return [event async for event in sub]


def replay_ok(store: TraceStore, trace_id: TraceId) -> Replay:
    replayed = replay_trace(store, trace_id)
    assert isinstance(replayed, Ok), replayed
    return replayed.value


def as_json(events: Sequence[TraceEvent]) -> list[dict[str, JsonValue]]:
    return [event_to_json_dict(e) for e in events]


def assert_complete_trace(replay: Replay, kinds: list[EventKind]) -> None:
    assert [e.seq for e in replay.events] == list(range(1, len(kinds) + 1))
    assert list(replay.kinds) == kinds
    assert replay.is_contiguous and replay.gaps == ()
    assert (replay.first_seq, replay.last_seq) == (1, len(kinds))


def raw_database_text(path: Path) -> str:
    """Every value of every table, read straight from the SQLite file, read-only."""
    uri = path.resolve().as_uri() + "?mode=ro"
    chunks: list[str] = []
    with closing(sqlite3.connect(uri, uri=True)) as raw:
        names = [r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for name in names:  # names come from sqlite_master, never from input
            for row in raw.execute(f'SELECT * FROM "{name}"'):  # noqa: S608
                chunks.extend(
                    cell.decode("latin-1") if isinstance(cell, bytes) else str(cell) for cell in row
                )
    return "\n".join(chunks)


def file_bytes_text(directory: Path) -> str:
    """Every byte of every file in ``directory`` (database, WAL, backups), as text."""
    return "\n".join(
        p.read_bytes().decode("latin-1") for p in sorted(directory.iterdir()) if p.is_file()
    )


# --- 1. one request: live == persisted == replay ----------------------------


def test_request_persists_streams_live_and_replays_identically(tmp_path: Path) -> None:
    """Requirements 6.1, 6.4, 6.5: the three views of a request are the same events."""
    kinds = expected_kinds(deltas=3)
    with rig(tmp_path) as r:
        layer, recorder = make_layer(model_script())
        trace = r.emitter.begin()

        async def main() -> tuple[list[EmitOutcome], list[TraceEvent]]:
            consumer = asyncio.create_task(drain(r.bus.subscribe()))
            outcomes = await play_request(trace, layer)
            r.bus.close()
            return outcomes, await consumer

        outcomes, live = run(main())

        read = r.store.read_trace(trace.trace_id)
        assert isinstance(read, Ok), read
        stored = list(read.value)
        replay = replay_ok(r.store, trace.trace_id)

        # the same events, event for event
        assert live == stored == list(replay.events)
        assert replay_equals(live, replay)
        assert as_json(live) == as_json(stored) == as_json(replay.events)
        # ordered, contiguous, complete
        assert_complete_trace(replay, kinds)
        assert replay.has_terminal
        assert all(e.trace_id == trace.trace_id for e in live)
        # every hand-emitted event was persisted without redaction; the recorder saw nothing odd
        assert all(o.persisted and o.store_error_code is None and o.redactions == 0 for o in outcomes)
        assert (recorder.unattached_records, recorder.failed_records) == (0, 0)
        # timestamps: timezone-aware UTC, never going backwards
        assert all(e.at.tzinfo is not None and e.at.utcoffset() == timedelta(0) for e in live)
        assert [e.at for e in live] == sorted(e.at for e in live)
        # the model.call arrived through the provider layer, with the real call facts
        calls = [e for e in live if e.kind is EventKind.MODEL_CALL]
        assert len(calls) == 1
        call = calls[0].data
        assert (call["provider"], call["model"], call["fallback"]) == ("groq", "g-model", False)
        assert (call["outcome"], call["total_tokens"], call["finish_reason"]) == ("completed", 7, "stop")
        # the trace list shows the shape of the request, never its words
        listed = r.store.list_traces()
        assert isinstance(listed, Ok)
        assert [(s.trace_id, s.event_count, s.request_summary) for s in listed.value] == [
            (trace.trace_id, len(kinds), "chat, 5 chars")
        ]


# --- 2. no planted secret on any surface ------------------------------------


@dataclass(frozen=True, slots=True)
class Planted:
    configured: str  # held by the Redactor
    key: str  # credential-shaped
    header_value: str  # value under a header-like key
    bearer: str  # token in an Authorization line

    @property
    def all(self) -> tuple[str, ...]:
        return (self.configured, self.key, self.header_value, self.bearer)


def planted_secrets() -> Planted:
    """Fake secrets built by concatenation so no source line looks like a key."""
    return Planted(
        configured="cfgsecret" + "-flow-" + "24680",
        key="gsk_" + "Zx9cVb7nMq1wEr4t" + "YuIoPl33",
        header_value="hdr" + "-plainvalue-" + "99",
        bearer="tok" + "En" + "abcdefgh12345",
    )


def leaks(text: str, secrets: Sequence[str]) -> list[str]:
    """Names (never values) of what leaked into ``text``."""
    found = [f"secret#{i}" for i, s in enumerate(secrets) if s in text]
    if contains_secret_shape(text):
        found.append("credential_shape")
    return found


def test_planted_secrets_appear_on_no_surface_and_placeholders_mark_the_spot(tmp_path: Path) -> None:
    """Requirement 6.6: not in the SQLite file, the live stream, the replay or any outcome or error."""
    p = planted_secrets()
    arguments: dict[str, JsonValue] = {
        "topic": "weather",
        "query": f"find {p.key} please",
        "nested": {
            "deep": [f"a {p.configured} b", {"inner": p.key}],
            "note": f"Authorization: Bearer {p.bearer}",
        },
        "api_key": p.header_value,
        f"k_{p.configured}": 1,
    }
    rejected: list[Result[EmitOutcome, MellowError]] = []

    with rig(tmp_path, Redactor([p.configured])) as r:
        layer, recorder = make_layer(model_script())
        trace = r.emitter.begin()

        async def checkpoint(label: str) -> None:
            if label != "context":
                return
            # Identifier-like fields cannot carry a placeholder: the event is dropped, not stored.
            before = trace.last_seq
            rejected.append(
                trace.emit(
                    EventKind.TOOL_RESULT,
                    {"tool": p.configured, "call_id": "call_9", "status": "ok", "duration_ms": 1, "error_code": None},
                )
            )
            rejected.append(
                trace.emit(
                    EventKind.TOOL_INVOKED, {"tool": "capability_status", "arguments": {}, "call_id": p.key}
                )
            )
            rejected.append(
                trace.emit(
                    EventKind.CONTEXT_ASSEMBLED,
                    {
                        "messages": 1,
                        "tools_offered": [p.key],
                        "approx_tokens": 1,
                        "budget_tokens": 2,
                        "manifest_included": False,
                    },
                )
            )
            assert trace.last_seq == before  # rejected events consume no sequence number

        async def main() -> tuple[list[EmitOutcome], list[TraceEvent]]:
            consumer = asyncio.create_task(drain(r.bus.subscribe()))
            outcomes = await play_request(trace, layer, tool_arguments=arguments, checkpoint=checkpoint)
            r.bus.close()
            return outcomes, await consumer

        outcomes, live = run(main())
        replay = replay_ok(r.store, trace.trace_id)
        listed = r.store.list_traces()
        assert isinstance(listed, Ok)
        summaries: tuple[TraceSummary, ...] = listed.value
        database_text = raw_database_text(r.path)
        redactor_text = repr(Redactor([p.configured])) + str(Redactor([p.configured]))

    # the rejected events failed closed with the stable invalid code, and nothing leaked in the error
    assert len(rejected) == 3
    for result in rejected:
        assert isinstance(result, Err)
        assert result.error.code == INVALID_CODE
    # the trace itself is complete and contiguous despite the rejections
    assert_complete_trace(replay, expected_kinds(deltas=3))
    assert live == list(replay.events)
    invoked = next(o for o in outcomes if o.event.kind is EventKind.TOOL_INVOKED)
    assert invoked.persisted and invoked.redactions >= 6
    assert (recorder.unattached_records, recorder.failed_records) == (0, 0)

    surfaces = {
        "sqlite rows": database_text,
        "sqlite files": file_bytes_text(tmp_path),
        "live stream": json.dumps(as_json(live)),
        "replay": json.dumps(as_json(replay.events)) + repr(replay),
        "outcomes": repr(outcomes),
        "errors": "\n".join(f"{r_!r} {r_.error!s} {r_.error.args!r}" for r_ in rejected if isinstance(r_, Err)),
        "trace list": repr(summaries),
        "redactor": redactor_text,
    }
    for name, text in surfaces.items():
        assert text, name
        assert leaks(text, p.all) == [], name

    # placeholders mark where the secrets were, and harmless values survive
    for name in ("sqlite rows", "live stream", "replay"):
        for marker in ("[redacted:configured_secret]", "[redacted:credential_pattern]", "[redacted:authorization_header]"):
            assert marker in surfaces[name], (name, marker)
    stored_args = next(e for e in replay.events if e.kind is EventKind.TOOL_INVOKED).data["arguments"]
    assert stored_args["topic"] == "weather"  # type: ignore[index]
    assert stored_args["api_key"] == "[redacted:authorization_header]"  # type: ignore[index]


# --- 3. subscriber disconnect mid-stream ------------------------------------


@pytest.mark.parametrize("mode", ["cancelled", "self_close"])
def test_subscriber_leaving_mid_stream_does_not_affect_emitter_or_other_subscriber(
    tmp_path: Path, mode: str
) -> None:
    """Requirement 6.4: a consumer cancelled or closing itself after exactly k events changes nothing else."""
    k = 4  # input.received, context.assembled, model.call, tool.invoked
    with rig(tmp_path) as r:
        layer, recorder = make_layer(model_script())
        trace = r.emitter.begin()
        seen_by_leaver: list[TraceEvent] = []

        async def main() -> tuple[list[TraceEvent], list[EmitOutcome], int, int]:
            reached = asyncio.Event()
            survivor = r.bus.subscribe()
            leaver = r.bus.subscribe()
            assert r.bus.subscriber_count == 2

            async def leave() -> None:
                async with leaver:  # closes on cancellation too
                    async for event in leaver:
                        seen_by_leaver.append(event)
                        if len(seen_by_leaver) == k:
                            reached.set()
                            if mode == "self_close":
                                leaver.close()

            survivor_task = asyncio.create_task(drain(survivor))
            leaver_task = asyncio.create_task(leave())
            count_after_leave = -1

            async def checkpoint(label: str) -> None:
                nonlocal count_after_leave
                if label != "tool.invoked":
                    return
                await reached.wait()
                if mode == "cancelled":
                    leaver_task.cancel()
                outcome = (await asyncio.gather(leaver_task, return_exceptions=True))[0]
                assert outcome is None or isinstance(outcome, asyncio.CancelledError)
                count_after_leave = r.bus.subscriber_count

            outcomes = await play_request(trace, layer, checkpoint=checkpoint)
            r.bus.close()
            return await survivor_task, outcomes, count_after_leave, int(leaver.closed)

        live, outcomes, count_after_leave, leaver_closed = run(main())
        replay = replay_ok(r.store, trace.trace_id)

        assert leaver_closed == 1
        assert count_after_leave == 1  # the bus dropped the departed subscriber
        assert [e.seq for e in seen_by_leaver] == list(range(1, k + 1))
        # the emitter was unaffected: everything persisted, trace complete
        assert all(o.persisted and o.store_error_code is None for o in outcomes)
        assert_complete_trace(replay, expected_kinds(deltas=3))
        assert replay.has_terminal
        assert (recorder.unattached_records, recorder.failed_records) == (0, 0)
        # the surviving subscriber got everything, in order, matching the store
        assert live == list(replay.events)
        assert seen_by_leaver == live[:k]


def test_abandoned_subscriber_overflows_without_blocking_the_emitter(tmp_path: Path) -> None:
    """Requirement 6.4: a subscriber that stops reading loses its oldest events, nobody else loses any."""
    buffer = 2
    with rig(tmp_path) as r:
        layer, _recorder = make_layer(model_script())
        trace = r.emitter.begin()

        async def main() -> tuple[list[TraceEvent], list[TraceEvent], list[EmitOutcome], int, int, int]:
            survivor_task = asyncio.create_task(drain(r.bus.subscribe()))
            abandoned = r.bus.subscribe(max_buffered=buffer)  # never read
            outcomes = await play_request(trace, layer, deltas=6)
            dropped, count_during = abandoned.dropped, r.bus.subscriber_count
            r.bus.close()
            tail = await drain(abandoned)  # buffered events are still delivered after a bus close
            return await survivor_task, tail, outcomes, dropped, count_during, r.bus.subscriber_count

        live, tail, outcomes, dropped, count_during, count_after = run(main())
        replay = replay_ok(r.store, trace.trace_id)
        total = len(expected_kinds(deltas=6))

        assert all(o.persisted for o in outcomes)
        assert_complete_trace(replay, expected_kinds(deltas=6))
        assert replay.has_terminal
        assert live == list(replay.events) and len(live) == total
        assert dropped == total - buffer  # drop-oldest, counted
        assert tail == live[-buffer:]  # what remains is the newest events
        assert (count_during, count_after) == (2, 0)


# --- 4. partial trace after a "crash" ---------------------------------------


def test_partial_trace_survives_a_crash_and_a_new_trace_starts_at_one(tmp_path: Path) -> None:
    """Requirement 6.5: no terminal event is fine; the stored prefix replays and new traces are unaffected."""
    path = tmp_path / "trace.sqlite3"
    clock = SteppingClock()
    store = open_store(path, clock)
    store2: SqliteTraceStore | None = None
    try:
        bus = TraceBus()
        emitter = TraceEmitter(store, bus, Redactor(), clock)
        layer, _recorder = make_layer(model_script())
        trace = emitter.begin()
        old_id = trace.trace_id
        outcomes = run(play_request(trace, layer, deltas=2, finish=False))
        assert all(o.persisted for o in outcomes)
        # abrupt stop: nothing is flushed or finished on purpose
        store.close()
        bus.close()
        del emitter, bus, trace, layer

        store2 = open_store(path, clock)
        before = replay_ok(store2, old_id)
        assert_complete_trace(before, expected_kinds(deltas=2, finish=False))
        assert not before.has_terminal

        bus2 = TraceBus()
        emitter2 = TraceEmitter(store2, bus2, Redactor(), clock)
        fresh = emitter2.begin()
        assert fresh.trace_id != old_id
        first = emit_ok(fresh, EventKind.INPUT_RECEIVED, {"chars": 1, "channel": "chat"})
        assert first.persisted and first.event.seq == 1

        again = replay_ok(store2, old_id)
        assert replay_equals(before.events, again)  # the old trace is undisturbed
        new = replay_ok(store2, fresh.trace_id)
        assert [e.seq for e in new.events] == [1] and new.is_contiguous and not new.has_terminal
        listed = store2.list_traces()
        assert isinstance(listed, Ok)
        assert {s.trace_id for s in listed.value} == {old_id, fresh.trace_id}
    finally:
        store.close()
        if store2 is not None:
            store2.close()


# --- 5. two interleaved requests --------------------------------------------


def test_interleaved_requests_keep_independent_contiguous_traces(tmp_path: Path) -> None:
    """Requirements 6.1, 6.5: one emitter, store and bus; two requests; two separate traces."""
    with rig(tmp_path) as r:
        layer, recorder = make_layer(model_script("a1", "a2"), model_script("b1"))
        a, b = r.emitter.begin(), r.emitter.begin()
        assert a.trace_id != b.trace_id

        async def main() -> list[TraceEvent]:
            consumer = asyncio.create_task(drain(r.bus.subscribe()))
            await asyncio.gather(
                play_request(a, layer, deltas=2),
                play_request(b, layer, deltas=4),
            )
            r.bus.close()
            return await consumer

        live = run(main())
        ids = [str(e.trace_id) for e in live]
        switches = sum(1 for x, y in zip(ids, ids[1:], strict=False) if x != y)
        assert switches >= 2  # the live stream really was interleaved

        for trace, deltas in ((a, 2), (b, 4)):
            replay = replay_ok(r.store, trace.trace_id)
            mine = [e for e in live if e.trace_id == trace.trace_id]
            assert mine == list(replay.events)  # per-trace order preserved live
            assert replay_equals(mine, replay)
            assert_complete_trace(replay, expected_kinds(deltas))
            assert replay.has_terminal
            assert {e.trace_id for e in replay.events} == {trace.trace_id}
        assert len(live) == len(expected_kinds(2)) + len(expected_kinds(4))
        # each model.call landed in the trace of the request that made it
        assert (recorder.unattached_records, recorder.failed_records) == (0, 0)


# --- 6. store failure during a request --------------------------------------


class FlakyStore:
    """Thin double over the real store: ``append`` returns a chosen typed error for chosen sequence numbers."""

    def __init__(self, inner: TraceStore, failures: Mapping[int, TraceStoreError]) -> None:
        self._inner = inner
        self._failures = failures
        self.refused: list[int] = []

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        error = self._failures.get(event.seq)
        if error is not None:
            self.refused.append(event.seq)
            return Err(error)
        return self._inner.append(event)

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        return self._inner.read_trace(trace_id)

    def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
        return self._inner.list_traces(limit)


def test_store_failure_mid_request_keeps_the_request_going_and_shows_a_gap(tmp_path: Path) -> None:
    """Requirement 6.5, design Error Handling: the event is still live; replay reports the gap; no detail leaks."""
    failures = {
        3: TraceStoreError("The trace store is busy; try again.", code=STORE_BUSY),  # the model.call
        5: TraceStoreError(  # a misbehaving store: unsafe code and a message with SQL and a path
            "boom: SELECT * FROM trace_events at C:\\secret\\trace.sqlite3",
            code="C:\\secret path\\SELECT",
        ),
    }
    flaky: list[FlakyStore] = []

    def wrap(store: SqliteTraceStore) -> TraceStore:
        flaky.append(FlakyStore(store, failures))
        return flaky[0]

    with rig(tmp_path, wrap=wrap) as r:
        layer, recorder = make_layer(model_script())
        trace = r.emitter.begin()

        async def main() -> tuple[list[EmitOutcome], list[TraceEvent]]:
            consumer = asyncio.create_task(drain(r.bus.subscribe()))
            outcomes = await play_request(trace, layer)
            r.bus.close()
            return outcomes, await consumer

        outcomes, live = run(main())
        replay = replay_ok(r.store, trace.trace_id)

        total = len(expected_kinds(deltas=3))
        assert flaky[0].refused == [3, 5]
        # the request ran to its terminal event and every event reached the live stream
        assert [e.seq for e in live] == list(range(1, total + 1))
        assert live[-1].kind is EventKind.REPLY_COMPLETED
        assert (recorder.unattached_records, recorder.failed_records) == (0, 0)
        # outcomes: only the refused hand-emitted event is unpersisted, with a stable safe code
        by_seq = {o.event.seq: o for o in outcomes}
        assert (by_seq[5].persisted, by_seq[5].store_error_code) == (False, WRITE_FAILED)
        assert all(o.persisted and o.store_error_code is None for s, o in by_seq.items() if s != 5)
        # the replay shows the gaps instead of hiding them
        assert replay.gaps == (3, 5)
        assert not replay.is_contiguous
        assert replay.has_terminal
        assert (replay.first_seq, replay.last_seq) == (1, total)
        assert list(replay.events) == [e for e in live if e.seq not in (3, 5)]
        assert not replay_equals(live, replay)
        # nothing surfaced carries SQL, a path or the store's message
        surfaced = repr(outcomes) + repr(replay) + json.dumps(as_json(live))
        for fragment in ("SELECT", "INSERT", "secret", "sqlite", str(tmp_path), "boom"):
            assert fragment not in surfaced, fragment


# --- 7. closed bus mid-request ----------------------------------------------


def test_bus_closed_mid_request_stops_live_delivery_but_not_persistence(tmp_path: Path) -> None:
    """Requirement 6.4: after ``bus.close()`` publish is a no-op and the emitter carries on."""
    k = 4
    with rig(tmp_path) as r:
        layer, _recorder = make_layer(model_script())
        trace = r.emitter.begin()

        async def checkpoint(label: str) -> None:
            if label == "tool.invoked":
                r.bus.close()

        async def main() -> tuple[list[EmitOutcome], list[TraceEvent], list[TraceEvent]]:
            consumer = asyncio.create_task(drain(r.bus.subscribe()))
            outcomes = await play_request(trace, layer, checkpoint=checkpoint)
            live = await consumer  # ends cleanly because the bus closed
            late = await drain(r.bus.subscribe())  # subscribing to a closed bus is an empty stream
            return outcomes, live, late

        outcomes, live, late = run(main())
        replay = replay_ok(r.store, trace.trace_id)

        assert r.bus.closed and r.bus.subscriber_count == 0
        assert all(o.persisted and o.store_error_code is None for o in outcomes)
        assert_complete_trace(replay, expected_kinds(deltas=3))
        assert replay.has_terminal
        assert live == list(replay.events)[:k]  # live delivery stopped at the close
        assert late == []
