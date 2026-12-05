"""Trace replay: read a stored trace back, in order, with cheap integrity facts.

Pure domain code. It talks only to the ``TraceStore`` port; it does no I/O of
its own, reads no clock and uses no randomness.

Behaviour
---------
- An unknown trace id returns the store's ``TraceNotFound`` unchanged, so callers
  can branch on the type. A store that answers ``Ok(())`` for a trace id is
  treated the same way: an empty trace is "cannot be reconstructed", never an
  empty replay.
- Any other store error is returned as-is.
- The events are returned exactly as stored. They are verified, not re-sorted:
  a store that yields events out of order or with a repeated ``seq`` has a bug,
  and hiding it would make replay lie. That case is
  ``Err`` with code ``trace_replay_out_of_order``. The message is fixed and
  names no event data.
- A gap in the sequence (for example 1, 2, 4) is not an error. It is reported in
  ``Replay.gaps`` and ``Replay.is_contiguous`` so the caller can say the trace
  is incomplete.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from mellow.domain.trace.events import EventKind, TraceEvent
from mellow.domain.trace.store import TraceNotFound, TraceStore
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

OUT_OF_ORDER: Final = "trace_replay_out_of_order"
"""Code for a store that returned events out of order or with a duplicate ``seq``."""

MAX_REPORTED_GAPS: Final = 1000
"""Cap on ``Replay.gaps``, so a corrupt huge ``seq`` cannot build a huge tuple."""

_TERMINAL_KINDS: Final = frozenset({EventKind.REPLY_COMPLETED, EventKind.REPLY_INCOMPLETE})


class TraceReplayError(MellowError):
    """The store returned a trace that replay cannot trust."""

    default_code = OUT_OF_ORDER


@dataclass(frozen=True, slots=True)
class Replay:
    """A stored trace read back in order, plus integrity facts computed from it.

    ``gaps`` lists missing sequence numbers between 1 and ``last_seq`` (at most
    ``MAX_REPORTED_GAPS`` of them; ``is_contiguous`` is exact regardless).
    ``has_terminal`` is true when the trace has a ``reply.completed`` or
    ``reply.incomplete`` event.
    """

    trace_id: TraceId
    events: tuple[TraceEvent, ...]
    first_seq: int
    last_seq: int
    is_contiguous: bool
    gaps: tuple[int, ...]
    has_terminal: bool
    kinds: tuple[EventKind, ...]


def _not_found() -> Err[MellowError]:
    return Err(TraceNotFound("No trace with that id is stored."))


def _out_of_order() -> Err[MellowError]:
    return Err(TraceReplayError("The trace store returned events out of order."))


def _gaps(events: tuple[TraceEvent, ...]) -> tuple[int, ...]:
    missing: list[int] = []
    previous = 0
    for event in events:
        stop = min(event.seq, previous + 1 + (MAX_REPORTED_GAPS - len(missing)))
        missing.extend(range(previous + 1, stop))
        previous = event.seq
        if len(missing) >= MAX_REPORTED_GAPS:
            break
    return tuple(missing)


def replay_trace(store: TraceStore, trace_id: TraceId) -> Result[Replay, MellowError]:
    """Read trace ``trace_id`` from ``store`` and return it with integrity facts."""
    read = store.read_trace(trace_id)
    if isinstance(read, Err):
        return read
    events = tuple(read.value)
    if not events:
        return _not_found()
    previous = 0
    for event in events:
        if event.seq <= previous:
            return _out_of_order()
        previous = event.seq
    first, last = events[0].seq, events[-1].seq
    contiguous = first == 1 and last == len(events)
    return Ok(
        Replay(
            trace_id=trace_id,
            events=events,
            first_seq=first,
            last_seq=last,
            is_contiguous=contiguous,
            gaps=() if contiguous else _gaps(events),
            has_terminal=any(e.kind in _TERMINAL_KINDS for e in events),
            kinds=tuple(e.kind for e in events),
        )
    )


def latest_trace_id(store: TraceStore) -> Result[TraceId | None, MellowError]:
    """The newest stored trace's id, or ``Ok(None)`` when the store is empty."""
    listed = store.list_traces(limit=1)
    if isinstance(listed, Err):
        return listed
    if not listed.value:
        return Ok(None)
    return Ok(listed.value[0].trace_id)


def replay_equals(emitted: Sequence[TraceEvent], replay: Replay) -> bool:
    """True when ``emitted`` and ``replay.events`` are the same events in the same order."""
    return len(emitted) == len(replay.events) and all(
        a == b for a, b in zip(emitted, replay.events, strict=True)
    )
