"""TraceEmitter, RequestTrace, trace_scope and ContextTraceRecorder (task 3.4).

Async cases are driven with ``asyncio.run``. Fake secrets are built at run time
by concatenation so no key-shaped literal sits in the source. Nothing here
depends on the current directory, ``.env`` or the virtualenv.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import threading
from collections.abc import AsyncIterator, Callable, Mapping
from datetime import UTC, datetime, timedelta

import pytest

from mellow.domain.providers.layer import CallOutcome, ModelCallRecord
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import (
    ContextTraceRecorder,
    EmitOutcome,
    RequestTrace,
    TraceEmitter,
    current_trace,
    trace_scope,
)
from mellow.domain.trace.events import (
    INVALID_CODE,
    EventKind,
    JsonValue,
    TraceEvent,
    event_to_json_dict,
)
from mellow.domain.trace.redaction import Redactor
from mellow.domain.trace.store import (
    DUPLICATE_SEQUENCE,
    STORE_BUSY,
    WRITE_FAILED,
    TraceNotFound,
    TraceStoreError,
    TraceSummary,
)
from mellow.ports.chat_model import ModelTask
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

GUARD_SECONDS = 30
T0 = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)

DELTA: Mapping[str, JsonValue] = {"chars": 3}


def fake_provider_key() -> str:
    """A key-shaped value built at run time (matches the redactor's ``gsk_`` pattern)."""
    return "gsk_" + "Ab3dE6gH9jK2mN5pQ8sT" + "uVwXyZ01"


def configured_secret() -> str:
    """A configured secret that is also a valid identifier, so only redaction can break it."""
    return "cfgsecret" + "-value-" + "98765"


class SteppingClock:
    """Each ``now_utc()`` is one millisecond after the previous call. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._n = 0

    def now_utc(self) -> datetime:
        with self._lock:
            self._n += 1
            return T0 + timedelta(milliseconds=self._n)


class FakeStore:
    """Thread-safe in-memory ``TraceStore`` that records the order of appends."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.appended: list[TraceEvent] = []
        self._seen: set[tuple[str, int]] = set()

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        with self._lock:
            key = (str(event.trace_id), event.seq)
            if key in self._seen:
                return Err(TraceStoreError("duplicate", code=DUPLICATE_SEQUENCE))
            self._seen.add(key)
            self.appended.append(event)
        return Ok(None)

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        with self._lock:
            mine = tuple(e for e in self.appended if e.trace_id == trace_id)
        if not mine:
            return Err(TraceNotFound("No trace with that id is stored."))
        return Ok(tuple(sorted(mine, key=lambda e: e.seq)))

    def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
        return Ok(())


class FailingStore(FakeStore):
    def __init__(self, code: str) -> None:
        super().__init__()
        self._code = code
        self.calls = 0

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        self.calls += 1
        return Err(TraceStoreError("the store said no", code=self._code))


class RaisingStore(FakeStore):
    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        raise OSError("disk exploded")


class RecordingBus(TraceBus):
    """Bus that logs ``publish`` into a shared call log."""

    def __init__(self, log: list[tuple[str, int]]) -> None:
        super().__init__()
        self._log = log

    def publish(self, event: TraceEvent) -> None:
        self._log.append(("publish", event.seq))
        super().publish(event)


class LoggingStore(FakeStore):
    def __init__(self, log: list[tuple[str, int]]) -> None:
        super().__init__()
        self._log = log

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        self._log.append(("persist", event.seq))
        return super().append(event)


def id_factory(*ids: str) -> Callable[[], TraceId]:
    it = iter(ids)
    return lambda: TraceId(next(it))


def make_emitter(
    store: FakeStore | None = None,
    bus: TraceBus | None = None,
    redactor: Redactor | None = None,
    ids: Callable[[], TraceId] | None = None,
) -> tuple[TraceEmitter, FakeStore, TraceBus]:
    store = store if store is not None else FakeStore()
    bus = bus if bus is not None else TraceBus()
    emitter = TraceEmitter(
        store,
        bus,
        redactor if redactor is not None else Redactor(),
        SteppingClock(),
        ids if ids is not None else id_factory(*(f"trace-{n}" for n in range(1, 50))),
    )
    return emitter, store, bus


def emit_ok(trace: RequestTrace, kind: EventKind = EventKind.REPLY_DELTA, data: Mapping[str, JsonValue] = DELTA) -> EmitOutcome:
    result = trace.emit(kind, data)
    assert isinstance(result, Ok), result
    return result.value


async def _collect(sub: object) -> list[TraceEvent]:
    return [e async for e in sub]  # type: ignore[attr-defined]


def published(bus: TraceBus, sub: object) -> list[TraceEvent]:
    bus.close()
    return asyncio.run(asyncio.wait_for(_collect(sub), GUARD_SECONDS))


def dump(events: list[TraceEvent]) -> str:
    return json.dumps([event_to_json_dict(e) for e in events])


# --- sequence and ordering ---------------------------------------------------


def test_sequence_is_contiguous_from_one_and_timestamps_come_from_the_clock() -> None:
    emitter, store, _ = make_emitter()
    trace = emitter.begin()
    assert trace.last_seq == 0
    outcomes = [emit_ok(trace) for _ in range(5)]
    assert [o.event.seq for o in outcomes] == [1, 2, 3, 4, 5]
    assert trace.last_seq == 5
    assert all(o.persisted and o.store_error_code is None for o in outcomes)
    assert all(str(o.event.trace_id) == str(trace.trace_id) for o in outcomes)
    stamps = [o.event.at for o in outcomes]
    assert stamps == sorted(stamps) and len(set(stamps)) == 5
    assert all(s.utcoffset() == timedelta(0) for s in stamps)
    assert [e.seq for e in store.appended] == [1, 2, 3, 4, 5]


def test_two_interleaved_traces_have_independent_sequences() -> None:
    emitter, store, _ = make_emitter(ids=id_factory("a", "b"))
    a, b = emitter.begin(), emitter.begin()
    assert str(a.trace_id) == "a" and str(b.trace_id) == "b"
    order = [a, b, b, a, a, b]
    seen: dict[str, list[int]] = {"a": [], "b": []}
    for trace in order:
        seen[str(trace.trace_id)].append(emit_ok(trace).event.seq)
    assert seen == {"a": [1, 2, 3], "b": [1, 2, 3]}
    assert len(store.appended) == 6


def test_default_trace_ids_are_valid_and_distinct() -> None:
    emitter = TraceEmitter(FakeStore(), TraceBus(), Redactor(), SteppingClock())
    first, second = emitter.begin(), emitter.begin()
    assert first.trace_id != second.trace_id
    assert emit_ok(first).event.seq == 1
    assert emit_ok(second).event.seq == 1


def test_concurrent_emits_on_one_trace_are_contiguous_and_ordered() -> None:
    threads_n, per_thread = 8, 25
    total = threads_n * per_thread
    emitter, store, bus = make_emitter()
    sub = bus.subscribe(max_buffered=total)
    trace = emitter.begin()
    start = threading.Barrier(threads_n)
    results: list[list[EmitOutcome]] = [[] for _ in range(threads_n)]

    def worker(slot: int) -> None:
        start.wait(GUARD_SECONDS)
        for _ in range(per_thread):
            results[slot].append(emit_ok(trace))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(GUARD_SECONDS)
    assert not any(t.is_alive() for t in threads)

    returned = sorted(o.event.seq for slot in results for o in slot)
    assert returned == list(range(1, total + 1))
    assert [e.seq for e in store.appended] == list(range(1, total + 1))  # persisted order == seq order
    live = published(bus, sub)
    assert [e.seq for e in live] == list(range(1, total + 1))  # published order == seq order
    stamps = [e.at for e in store.appended]
    assert stamps == sorted(stamps)


def test_a_slow_store_write_on_one_trace_does_not_block_another_trace() -> None:
    entered, release = threading.Event(), threading.Event()

    class GatedStore(FakeStore):
        def append(self, event: TraceEvent) -> Result[None, MellowError]:
            if str(event.trace_id) == "slow":
                entered.set()
                release.wait(GUARD_SECONDS)
            return super().append(event)

    emitter, store, _ = make_emitter(store=GatedStore(), ids=id_factory("slow", "fast"))
    slow, fast = emitter.begin(), emitter.begin()
    holder = threading.Thread(target=lambda: emit_ok(slow))
    holder.start()
    try:
        assert entered.wait(GUARD_SECONDS)
        other = threading.Thread(target=lambda: emit_ok(fast))
        other.start()
        other.join(GUARD_SECONDS)
        finished_while_slow_was_blocked = not other.is_alive()
    finally:
        release.set()
        holder.join(GUARD_SECONDS)
    assert finished_while_slow_was_blocked
    assert {str(e.trace_id) for e in store.appended} == {"slow", "fast"}


# --- invalid events ------------------------------------------------------------


def test_rejected_event_consumes_no_sequence_and_is_neither_stored_nor_published() -> None:
    emitter, store, bus = make_emitter()
    sub = bus.subscribe()
    trace = emitter.begin()
    bad = trace.emit(EventKind.REPLY_DELTA, {"chars": "three"})  # type: ignore[dict-item]
    missing = trace.emit(EventKind.INPUT_RECEIVED, {"chars": 4})
    assert isinstance(bad, Err) and bad.error.code == INVALID_CODE
    assert isinstance(missing, Err) and missing.error.code == INVALID_CODE
    assert trace.last_seq == 0
    assert store.appended == []
    assert emit_ok(trace).event.seq == 1
    assert emit_ok(trace).event.seq == 2
    assert [e.seq for e in store.appended] == [1, 2]
    assert [e.seq for e in published(bus, sub)] == [1, 2]


def test_data_that_is_not_an_object_is_an_invalid_event_not_a_crash() -> None:
    emitter, store, _ = make_emitter()
    result = emitter.begin().emit(EventKind.REPLY_DELTA, ["x"])  # type: ignore[arg-type]
    assert isinstance(result, Err) and result.error.code == INVALID_CODE
    assert store.appended == []


# --- redaction ------------------------------------------------------------------


def test_planted_secret_in_tool_arguments_never_reaches_any_sink() -> None:
    key = fake_provider_key()
    emitter, store, bus = make_emitter(redactor=Redactor([configured_secret()]))
    sub = bus.subscribe()
    trace = emitter.begin()
    data: Mapping[str, JsonValue] = {
        "tool": "capability_status",
        "arguments": {
            "query": f"use {key} please",
            "nested": {"note": "x " + configured_secret()},
            "Authorization": "Bearer " + "abcdefgh12345678",
            "items": [key, 1],
        },
        "call_id": "call_1",
    }
    outcome = emit_ok(trace, EventKind.TOOL_INVOKED, data)
    assert outcome.redactions >= 4
    live = published(bus, sub)
    for text in (dump(store.appended), dump(live), repr(outcome), str(outcome)):
        assert key not in text
        assert configured_secret() not in text
        assert "abcdefgh12345678" not in text
    assert "[redacted:" in dump(store.appended)
    assert data["arguments"]["query"].startswith("use gsk_")  # type: ignore[index, union-attr]  # input untouched


def test_configured_secret_in_a_schema_field_fails_closed() -> None:
    secret = configured_secret()
    emitter, store, bus = make_emitter(redactor=Redactor([secret]))
    sub = bus.subscribe()
    trace = emitter.begin()
    record = _record()
    data = {
        "task": record.task.value, "provider": "groq", "model": secret, "fallback": False,
        "outcome": "completed", "error_code": None, "retryable": None, "latency_ms": 1.0,
        "first_event_ms": None, "prompt_tokens": None, "completion_tokens": None,
        "total_tokens": None, "finish_reason": None,
    }  # fmt: skip
    result = trace.emit(EventKind.MODEL_CALL, data)
    assert isinstance(result, Err) and result.error.code == INVALID_CODE
    assert secret not in str(result.error) and secret not in repr(result.error)
    assert store.appended == []
    assert trace.last_seq == 0
    ok = emit_ok(trace, EventKind.MODEL_CALL, {**data, "model": "m-1"})
    assert ok.event.seq == 1
    live = published(bus, sub)
    assert [e.seq for e in live] == [1]
    assert secret not in dump(live) + dump(store.appended)


def test_redaction_runs_before_persistence() -> None:
    key = fake_provider_key()
    seen_by_store: list[str] = []

    class SpyStore(FakeStore):
        def append(self, event: TraceEvent) -> Result[None, MellowError]:
            seen_by_store.append(dump([event]))
            return super().append(event)

    emitter, _, _ = make_emitter(store=SpyStore())
    emit_ok(
        emitter.begin(),
        EventKind.TOOL_INVOKED,
        {"tool": "t", "arguments": {"a": key}, "call_id": "c1"},
    )
    assert len(seen_by_store) == 1 and key not in seen_by_store[0]


# --- persist before publish, store failures --------------------------------------


def test_each_event_is_persisted_before_it_is_published() -> None:
    log: list[tuple[str, int]] = []
    emitter, _, _ = make_emitter(store=LoggingStore(log), bus=RecordingBus(log))
    trace = emitter.begin()
    for _ in range(3):
        emit_ok(trace)
    assert log == [
        ("persist", 1), ("publish", 1),
        ("persist", 2), ("publish", 2),
        ("persist", 3), ("publish", 3),
    ]  # fmt: skip


def test_store_failure_still_publishes_and_reports_a_stable_code() -> None:
    emitter, store, bus = make_emitter(store=FailingStore(STORE_BUSY))
    sub = bus.subscribe()
    trace = emitter.begin()
    outcomes = [emit_ok(trace) for _ in range(3)]
    assert [o.persisted for o in outcomes] == [False, False, False]
    assert {o.store_error_code for o in outcomes} == {STORE_BUSY}
    assert [o.event.seq for o in outcomes] == [1, 2, 3]  # sequence still advances
    assert [e.seq for e in published(bus, sub)] == [1, 2, 3]
    assert store.calls == 3


def test_a_duplicate_sequence_from_the_store_is_reported_the_same_way() -> None:
    emitter, _, bus = make_emitter(store=FailingStore(DUPLICATE_SEQUENCE))
    sub = bus.subscribe()
    outcome = emit_ok(emitter.begin())
    assert (outcome.persisted, outcome.store_error_code) == (False, DUPLICATE_SEQUENCE)
    assert len(published(bus, sub)) == 1


def test_an_unsafe_store_error_code_is_replaced_by_a_stable_one() -> None:
    unsafe = "C:\\Users\\someone\\trace.db: SELECT * FROM x"
    emitter, _, _ = make_emitter(store=FailingStore(unsafe))
    outcome = emit_ok(emitter.begin())
    assert outcome.store_error_code == WRITE_FAILED
    assert "Users" not in repr(outcome) and "SELECT" not in repr(outcome)


def test_an_unexpected_store_exception_propagates_and_publishes_nothing() -> None:
    emitter, _, bus = make_emitter(store=RaisingStore())
    sub = bus.subscribe()
    trace = emitter.begin()
    with pytest.raises(OSError):
        trace.emit(EventKind.REPLY_DELTA, DELTA)
    assert trace.last_seq == 0  # the sequence number was not consumed
    assert published(bus, sub) == []


def test_emit_outcome_is_frozen() -> None:
    emitter, _, _ = make_emitter()
    outcome = emit_ok(emitter.begin())
    with pytest.raises(Exception):  # noqa: B017 - exception type differs on 3.12 and 3.13
        outcome.persisted = False  # type: ignore[misc]
    assert outcome.persisted is True


# --- trace_scope -------------------------------------------------------------------


def test_trace_scope_sets_and_restores_the_current_trace() -> None:
    emitter, _, _ = make_emitter()
    outer, inner = emitter.begin(), emitter.begin()
    assert current_trace() is None
    with trace_scope(outer):
        assert current_trace() is outer
        with trace_scope(inner):
            assert current_trace() is inner
        assert current_trace() is outer
    assert current_trace() is None


def test_trace_scope_resets_when_the_body_raises() -> None:
    emitter, _, _ = make_emitter()
    with pytest.raises(ValueError):
        with trace_scope(emitter.begin()):
            raise ValueError("boom")
    assert current_trace() is None


def test_trace_scope_isolates_two_concurrent_tasks() -> None:
    emitter, store, _ = make_emitter(ids=id_factory("one", "two"))
    one, two = emitter.begin(), emitter.begin()

    async def request(trace: RequestTrace, n: int) -> list[str]:
        seen: list[str] = []
        with trace_scope(trace):
            for _ in range(n):
                await asyncio.sleep(0)  # interleave with the other task
                current = current_trace()
                assert current is trace
                seen.append(str(current.trace_id))
                emit_ok(current)
        return seen

    async def main() -> tuple[list[str], list[str]]:
        return await asyncio.gather(request(one, 4), request(two, 3))

    seen_one, seen_two = asyncio.run(main())
    assert seen_one == ["one"] * 4 and seen_two == ["two"] * 3
    assert current_trace() is None
    by_trace: dict[str, list[int]] = {}
    for event in store.appended:
        by_trace.setdefault(str(event.trace_id), []).append(event.seq)
    assert by_trace == {"one": [1, 2, 3, 4], "two": [1, 2, 3]}


def test_trace_scope_works_around_the_yields_of_an_async_generator() -> None:
    emitter, _, _ = make_emitter()
    trace = emitter.begin()

    async def stream() -> AsyncIterator[str | None]:
        with trace_scope(trace):
            for _ in range(2):
                yield str(current_trace().trace_id)  # type: ignore[union-attr]
                await asyncio.sleep(0)

    async def main() -> list[str | None]:
        got: list[str | None] = [x async for x in stream()]
        got.append(None if current_trace() is None else "leaked")
        return got

    assert asyncio.run(main()) == [str(trace.trace_id)] * 2 + [None]


def test_a_task_started_inside_a_scope_sees_a_copy_of_the_context() -> None:
    emitter, _, _ = make_emitter()
    trace = emitter.begin()

    async def child() -> RequestTrace | None:
        return current_trace()

    async def main() -> RequestTrace | None:
        with trace_scope(trace):
            return await asyncio.create_task(child())

    assert asyncio.run(main()) is trace


# --- ContextTraceRecorder --------------------------------------------------------------


def _record(
    outcome: CallOutcome = CallOutcome.COMPLETED,
    *,
    fallback: bool = False,
    provider: str = "groq",
    error_code: str | None = None,
    retryable: bool | None = None,
) -> ModelCallRecord:
    return ModelCallRecord(
        task=ModelTask.CHAT,
        provider=provider,
        model="llama-3.3-70b",
        fallback=fallback,
        outcome=outcome,
        error_code=error_code,
        retryable=retryable,
        latency_ms=12.5,
        first_event_ms=3.0 if outcome is CallOutcome.COMPLETED else None,
        prompt_tokens=10 if outcome is CallOutcome.COMPLETED else None,
        completion_tokens=5 if outcome is CallOutcome.COMPLETED else None,
        total_tokens=15 if outcome is CallOutcome.COMPLETED else None,
        finish_reason="stop" if outcome is CallOutcome.COMPLETED else None,
    )


@pytest.mark.parametrize(
    "record",
    [
        _record(CallOutcome.COMPLETED),
        _record(CallOutcome.INCOMPLETE),
        _record(CallOutcome.ERROR, fallback=True, error_code="timeout", retryable=True),
        _record(CallOutcome.CANCELLED),
    ],
    ids=["completed", "incomplete", "error", "cancelled"],
)
def test_recorder_emits_a_valid_model_call_event_for_every_outcome(record: ModelCallRecord) -> None:
    emitter, store, _ = make_emitter()
    recorder = ContextTraceRecorder()
    trace = emitter.begin()
    with trace_scope(trace):
        recorder.record(record)
    assert (recorder.unattached_records, recorder.failed_records) == (0, 0)
    assert len(store.appended) == 1
    event = store.appended[0]
    assert event.kind is EventKind.MODEL_CALL and event.seq == 1
    assert event.data["outcome"] == record.outcome.value
    assert event.data["fallback"] is record.fallback
    assert event.data["provider"] == "groq" and event.data["task"] == "chat"
    assert event.data["error_code"] == record.error_code


def test_recorder_without_a_scope_drops_the_record_and_counts_it() -> None:
    emitter, store, _ = make_emitter()
    emitter.begin()
    recorder = ContextTraceRecorder()
    recorder.record(_record())
    recorder.record(_record())
    assert recorder.unattached_records == 2
    assert recorder.failed_records == 0
    assert store.appended == []


def test_recorder_swallows_an_invalid_event_into_failed_records() -> None:
    emitter, store, _ = make_emitter()
    recorder = ContextTraceRecorder()
    with trace_scope(emitter.begin()):
        recorder.record(_record(provider="not a valid provider name"))
        recorder.record(_record())
    assert recorder.failed_records == 1
    assert recorder.unattached_records == 0
    assert [e.seq for e in store.appended] == [1]  # the rejected record consumed no sequence


def test_recorder_records_into_the_trace_of_each_task() -> None:
    emitter, store, _ = make_emitter(ids=id_factory("p", "q"))
    p, q = emitter.begin(), emitter.begin()
    recorder = ContextTraceRecorder()

    async def request(trace: RequestTrace, n: int) -> None:
        with trace_scope(trace):
            for _ in range(n):
                await asyncio.sleep(0)
                recorder.record(_record())

    async def main() -> None:
        await asyncio.gather(request(p, 3), request(q, 2))

    asyncio.run(main())
    counts = itertools.groupby(sorted(str(e.trace_id) for e in store.appended))
    assert {k: len(list(v)) for k, v in counts} == {"p": 3, "q": 2}
    assert recorder.unattached_records == 0
