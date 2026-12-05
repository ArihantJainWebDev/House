"""Trace emitter: allocate a sequence number, redact, persist, then publish.

One ``TraceEmitter`` is built at start-up. For each Owner request the
Reasoning Loop calls ``begin()`` to get a ``RequestTrace`` and emits that
request's events into it.

Pipeline for every event, in this order
---------------------------------------
1. REDACT a copy of ``data`` with the ``Redactor``. Redaction runs before
   validation, persistence and publication, so nothing secret reaches any sink.
2. BUILD and VALIDATE with ``make_event`` (next sequence number, time from the
   injected ``Clock``). Fail closed: if the redacted data is no longer valid for
   the kind's schema (a placeholder in an identifier field, say), the event is
   dropped, not stored, not published, and ``Err`` with code
   ``trace_event_invalid`` is returned. The sequence counter advances only for
   events that pass this step, so valid events get contiguous 1, 2, 3, ...
3. PERSIST with ``store.append``.
4. PUBLISH to the bus.

A store failure does not stop step 4 (design, Error Handling: the event still
reaches live subscribers and the request continues). ``EmitOutcome`` records
``persisted`` and a stable safe ``store_error_code``. The sequence number is
consumed anyway, because the event was published with it.

``emit`` returns expected failures and never raises for them. An UNEXPECTED
exception (a store or clock that raises instead of returning ``Err``) is not
caught: only the outermost request boundary may do that. If ``store.append``
raises, the sequence number is not consumed and the event is not published.

Concurrency
-----------
Each ``RequestTrace`` has its own ``threading.Lock``, held across steps 2 to 4,
so concurrent emitters on one trace produce a contiguous, strictly increasing
sequence, persisted and published in sequence order, with timestamps that never
go backwards. Redaction (step 1) is pure and runs outside the lock. There is no
emitter-wide lock: different traces never wait for each other. The only shared
serialisation points are the store's own lock and the bus's short locks.

Privacy (decision 0007)
-----------------------
Neither the emitter nor the bus sees conversation text. ``emit`` accepts only a
closed ``EventKind`` and a data mapping that must satisfy that kind's schema;
there is no API for free text.

Per-request context
-------------------
The Provider Layer is built once, but a trace belongs to one request. A
module-level ``ContextVar`` holds the current ``RequestTrace`` for the current
asyncio task (per-task context, not shared state: each task sees only what its
own context set, and tasks created inside a scope inherit a copy). The
Reasoning Loop wraps each request in ``trace_scope(trace)``; the
``ContextTraceRecorder`` reads ``current_trace()`` to attach ``model.call``
events to the right request.
"""

from __future__ import annotations

import contextvars
import re
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

from mellow.domain.providers.layer import ModelCallRecord
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.events import (
    INVALID_CODE,
    EventKind,
    JsonValue,
    TraceEvent,
    make_event,
    model_call_data,
)
from mellow.domain.trace.redaction import Redactor
from mellow.domain.trace.store import WRITE_FAILED, TraceStore
from mellow.shared.clock import Clock
from mellow.shared.errors import MellowError, ValidationError
from mellow.shared.ids import TraceId, new_trace_id
from mellow.shared.types import Err, Ok, Result

_SAFE_CODE_RE: Final = re.compile(r"[a-z0-9][a-z0-9_.\-]{0,63}")


@dataclass(frozen=True, slots=True)
class EmitOutcome:
    """What happened to one accepted event.

    ``persisted`` is False when the store refused the event; ``store_error_code``
    is then a stable code such as ``trace_store_busy`` (never SQL, a path or
    event data). ``redactions`` counts values the guard replaced.
    """

    event: TraceEvent
    persisted: bool
    store_error_code: str | None
    redactions: int


def _safe_code(error: object) -> str:
    """A stable machine code from a store error; anything unexpected becomes ``trace_write_failed``."""
    code = getattr(error, "code", None)
    if isinstance(code, str) and _SAFE_CODE_RE.fullmatch(code):
        return code
    return WRITE_FAILED


class RequestTrace:
    """The trace of one request: its id, its sequence counter and its lock.

    Create it with ``TraceEmitter.begin()``. It is not a snapshot; it is
    mutable (the counter advances) and safe to share between threads.
    """

    def __init__(
        self,
        trace_id: TraceId,
        store: TraceStore,
        bus: TraceBus,
        redactor: Redactor,
        clock: Clock,
    ) -> None:
        self._trace_id = trace_id
        self._store = store
        self._bus = bus
        self._redactor = redactor
        self._clock = clock
        self._lock = threading.Lock()
        self._last_seq = 0

    @property
    def trace_id(self) -> TraceId:
        return self._trace_id

    @property
    def last_seq(self) -> int:
        """Sequence number of the last accepted event (0 before the first)."""
        return self._last_seq

    def emit(
        self, kind: EventKind, data: Mapping[str, JsonValue]
    ) -> Result[EmitOutcome, MellowError]:
        """Redact, validate, persist and publish one event. See the module docstring."""
        if not isinstance(data, Mapping):
            return Err(ValidationError("trace event data must be an object", code=INVALID_CODE))
        redacted = self._redactor.redact(data)
        with self._lock:
            seq = self._last_seq + 1
            built = make_event(str(self._trace_id), seq, self._clock.now_utc(), kind, redacted.data)
            if isinstance(built, Err):
                return Err(built.error)
            event = built.value
            stored = self._store.append(event)
            self._last_seq = seq
            self._bus.publish(event)
        if isinstance(stored, Err):
            return Ok(EmitOutcome(event, False, _safe_code(stored.error), redacted.redactions))
        return Ok(EmitOutcome(event, True, None, redacted.redactions))


class TraceEmitter:
    """Factory of ``RequestTrace`` objects sharing one store, bus, redactor and clock."""

    def __init__(
        self,
        store: TraceStore,
        bus: TraceBus,
        redactor: Redactor,
        clock: Clock,
        new_trace_id: Callable[[], TraceId] = new_trace_id,
    ) -> None:
        self._store = store
        self._bus = bus
        self._redactor = redactor
        self._clock = clock
        self._new_trace_id = new_trace_id

    def begin(self) -> RequestTrace:
        """Start the trace of a new request. The first stored event creates its row."""
        return RequestTrace(
            self._new_trace_id(), self._store, self._bus, self._redactor, self._clock
        )


# --- per-request context ----------------------------------------------------

_CURRENT: contextvars.ContextVar[RequestTrace | None] = contextvars.ContextVar(
    "mellow_current_trace", default=None
)
"""Per-task context (not shared state): the trace of the request this task is handling."""


def current_trace() -> RequestTrace | None:
    """The ``RequestTrace`` set by the innermost ``trace_scope`` in this context, if any."""
    return _CURRENT.get()


@contextmanager
def trace_scope(trace: RequestTrace) -> Iterator[RequestTrace]:
    """Make ``trace`` the current trace for this context, restoring the previous one on exit.

    Safe across asyncio tasks (each task has its own context) and around
    ``yield`` points of async generators. If the scope exits in a different
    context than it entered (an async generator finalised by the event loop),
    the entering context is gone and there is nothing to restore.
    """
    token = _CURRENT.set(trace)
    try:
        yield trace
    finally:
        try:
            _CURRENT.reset(token)
        except ValueError:
            pass


class ContextTraceRecorder:
    """``ModelCallRecorder`` that emits ``model.call`` events into the current trace.

    Built once and handed to the Provider Layer. ``record`` never raises for
    expected failures:

    - ``unattached_records`` counts records that arrived with no current trace
      and were dropped. Any value above zero means a wiring bug: the Reasoning
      Loop (task 5.4) always opens ``trace_scope`` around a request.
    - ``failed_records`` counts records whose ``emit`` returned ``Err`` (for
      example an invalid event). The failure is swallowed so a trace problem
      cannot break the model call that is being recorded.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._unattached = 0
        self._failed = 0

    @property
    def unattached_records(self) -> int:
        return self._unattached

    @property
    def failed_records(self) -> int:
        return self._failed

    def record(self, record: ModelCallRecord) -> None:
        trace = current_trace()
        if trace is None:
            with self._lock:
                self._unattached += 1
            return
        if isinstance(trace.emit(EventKind.MODEL_CALL, model_call_data(record)), Err):
            with self._lock:
                self._failed += 1
