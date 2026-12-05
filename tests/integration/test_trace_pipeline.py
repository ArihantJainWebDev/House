"""Emitter, bus, redactor and the REAL SQLite store wired together (task 3.4).

Also drives a ``ProviderLayer`` with scripted models through the
``ContextTraceRecorder`` for an end-to-end ``model.call`` trace. Everything is
offline, uses a per-test temporary directory, closes the store before the
directory goes away (Windows file locks) and builds fake secrets at run time.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mellow.adapters.provider_fake import ScriptedChatModel, error_script, text_reply
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.providers.errors import ProviderErrorCode as Code
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import (
    ContextTraceRecorder,
    EmitOutcome,
    RequestTrace,
    TraceEmitter,
    trace_scope,
)
from mellow.domain.trace.events import EventKind, TraceEvent, event_to_json_dict
from mellow.domain.trace.redaction import Redactor
from mellow.domain.trace.store import STORE_CLOSED
from mellow.ports.chat_model import (
    ChatModel,
    Message,
    ModelRef,
    ModelRequest,
    ModelTask,
    UsageReport,
)
from mellow.shared.types import Err, Ok

GUARD_SECONDS = 30
T0 = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)
GROQ = ModelRef("groq", "g-model")
ROUTER = ModelRef("openrouter", "r-model")


class SteppingClock:
    """Each ``now_utc()`` is one millisecond after the previous call. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._n = 0

    def now_utc(self) -> datetime:
        with self._lock:
            self._n += 1
            return T0 + timedelta(milliseconds=self._n)


@contextmanager
def pipeline(
    tmp_path: Path, redactor: Redactor | None = None
) -> Iterator[tuple[TraceEmitter, SqliteTraceStore, TraceBus, Path]]:
    clock = SteppingClock()
    path = tmp_path / "trace.sqlite3"
    opened = SqliteTraceStore.open(path, clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    bus = TraceBus()
    try:
        yield TraceEmitter(store, bus, redactor or Redactor(), clock), store, bus, path
    finally:
        bus.close()
        store.close()


def emit_ok(trace: RequestTrace, kind: EventKind, data: dict[str, object]) -> EmitOutcome:
    result = trace.emit(kind, data)  # type: ignore[arg-type]
    assert isinstance(result, Ok), result
    return result.value


async def _collect(sub: object) -> list[TraceEvent]:
    return [e async for e in sub]  # type: ignore[attr-defined]


def as_json(events: list[TraceEvent] | tuple[TraceEvent, ...]) -> list[dict[str, object]]:
    return [event_to_json_dict(e) for e in events]  # type: ignore[misc]


def test_provider_fallback_produces_two_model_call_events_in_order(tmp_path: Path) -> None:
    models: dict[ModelRef, ChatModel] = {
        GROQ: ScriptedChatModel(
            [error_script(Code.RATE_LIMITED, "groq", "g-model")], provider="groq", model="g-model"
        ),
        ROUTER: ScriptedChatModel(
            [text_reply("hello", usage=UsageReport(3, 4, 7))],
            provider="openrouter",
            model="r-model",
        ),
    }
    with pipeline(tmp_path) as (emitter, store, bus, _):
        recorder = ContextTraceRecorder()
        layer = ProviderLayer(
            {ModelTask.CHAT: [GROQ, ROUTER]}, models.get, SteppingClock(), recorder
        )
        sub = bus.subscribe()
        trace = emitter.begin()

        async def request() -> None:
            with trace_scope(trace):
                emit_ok(trace, EventKind.INPUT_RECEIVED, {"chars": 5, "channel": "chat"})
                request_ = ModelRequest(task=ModelTask.CHAT, messages=(Message("user", "hi"),))
                async for _event in layer.stream(request_):
                    pass
                emit_ok(
                    trace,
                    EventKind.REPLY_COMPLETED,
                    {"finish_reason": "stop", "chars": 5, "chunks": 1},
                )

        asyncio.run(request())
        bus.close()
        live = asyncio.run(asyncio.wait_for(_collect(sub), GUARD_SECONDS))

        read = store.read_trace(trace.trace_id)
        assert isinstance(read, Ok), read
        stored = read.value
        assert [e.seq for e in stored] == [1, 2, 3, 4]
        assert [e.kind for e in stored] == [
            EventKind.INPUT_RECEIVED,
            EventKind.MODEL_CALL,
            EventKind.MODEL_CALL,
            EventKind.REPLY_COMPLETED,
        ]
        first, second = stored[1], stored[2]
        assert (first.data["provider"], first.data["fallback"]) == ("groq", False)
        assert (first.data["outcome"], first.data["error_code"]) == ("error", "rate_limited")
        assert first.data["retryable"] is True
        assert (second.data["provider"], second.data["fallback"]) == ("openrouter", True)
        assert second.data["outcome"] == "completed"
        assert (second.data["prompt_tokens"], second.data["total_tokens"]) == (3, 7)
        assert second.data["finish_reason"] == "stop"
        assert (recorder.unattached_records, recorder.failed_records) == (0, 0)
        # replay reproduces the live stream exactly
        assert as_json(stored) == as_json(live)


def test_planted_secrets_never_reach_the_stored_row_or_the_live_stream(tmp_path: Path) -> None:
    key = "gsk_" + "Qw3rTy6uIo9pAs2dFg5h" + "JkLzXc78"
    configured = "cfgsecret" + "-value-" + "13579"
    with pipeline(tmp_path, Redactor([configured])) as (emitter, store, bus, path):
        sub = bus.subscribe()
        trace = emitter.begin()
        outcome = emit_ok(
            trace,
            EventKind.TOOL_INVOKED,
            {
                "tool": "capability_status",
                "arguments": {"q": f"x {key}", "k": configured, "headers": {"a": "b"}},
                "call_id": "call_9",
            },
        )
        rejected = trace.emit(
            EventKind.TOOL_RESULT,
            {"tool": configured, "call_id": "call_9", "status": "ok", "duration_ms": 1, "error_code": None},
        )
        assert isinstance(rejected, Err)
        assert outcome.persisted and outcome.redactions >= 3
        bus.close()
        live = asyncio.run(asyncio.wait_for(_collect(sub), GUARD_SECONDS))
        with closing(sqlite3.connect(path)) as raw:
            rows = [r[0] for r in raw.execute("SELECT data_json FROM trace_events")]
        everything = "\n".join(rows) + json.dumps(as_json(live)) + repr(outcome) + str(rejected)
        assert key not in everything and configured not in everything
        assert len(rows) == 1 and len(live) == 1
        read = store.read_trace(trace.trace_id)
        assert isinstance(read, Ok) and len(read.value) == 1


def test_closed_store_still_delivers_live_and_reports_a_stable_code(tmp_path: Path) -> None:
    with pipeline(tmp_path) as (emitter, store, bus, _):
        sub = bus.subscribe()
        trace = emitter.begin()
        first = emit_ok(trace, EventKind.REPLY_DELTA, {"chars": 1})
        store.close()
        second = emit_ok(trace, EventKind.REPLY_DELTA, {"chars": 2})
        third = emit_ok(trace, EventKind.REPLY_DELTA, {"chars": 3})
        assert first.persisted and first.store_error_code is None
        assert (second.persisted, second.store_error_code) == (False, STORE_CLOSED)
        assert (third.persisted, third.store_error_code) == (False, STORE_CLOSED)
        bus.close()
        live = asyncio.run(asyncio.wait_for(_collect(sub), GUARD_SECONDS))
        assert [e.seq for e in live] == [1, 2, 3]


def test_concurrent_emits_on_one_trace_persist_contiguously_in_sequence_order(tmp_path: Path) -> None:
    threads_n, per_thread = 4, 10
    with pipeline(tmp_path) as (emitter, store, bus, path):
        trace = emitter.begin()
        start = threading.Barrier(threads_n)

        def worker() -> None:
            start.wait(GUARD_SECONDS)
            for _ in range(per_thread):
                emit_ok(trace, EventKind.REPLY_DELTA, {"chars": 1})

        threads = [threading.Thread(target=worker) for _ in range(threads_n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(GUARD_SECONDS)
        assert not any(t.is_alive() for t in threads)
        read = store.read_trace(trace.trace_id)
        assert isinstance(read, Ok), read
        assert [e.seq for e in read.value] == list(range(1, threads_n * per_thread + 1))
        stamps = [e.at for e in read.value]
        assert stamps == sorted(stamps)
        # insertion order (rowid) equals sequence order
        with closing(sqlite3.connect(path)) as raw:
            inserted = [r[0] for r in raw.execute("SELECT seq FROM trace_events ORDER BY rowid")]
        assert inserted == list(range(1, threads_n * per_thread + 1))


def test_two_requests_get_separate_traces_in_the_real_store(tmp_path: Path) -> None:
    with pipeline(tmp_path) as (emitter, store, _bus, _):
        a, b = emitter.begin(), emitter.begin()
        for trace in (a, b, a, b, a):
            emit_ok(trace, EventKind.REPLY_DELTA, {"chars": 1})
        ra, rb = store.read_trace(a.trace_id), store.read_trace(b.trace_id)
        assert isinstance(ra, Ok) and isinstance(rb, Ok)
        assert [e.seq for e in ra.value] == [1, 2, 3]
        assert [e.seq for e in rb.value] == [1, 2]
