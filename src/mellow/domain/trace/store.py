"""The Trace Store port: append-only storage and replay of trace events.

Why this lives in ``domain`` (decision 0008)
--------------------------------------------
The port is written in terms of ``TraceEvent``, which is a domain type. The
layer rule (``interfaces > application > domain > ports > shared``) forbids a
module in ``ports`` from importing ``domain``, so the interface sits next to the
type it carries. ``domain`` owns the interface and an adapter implements it;
adapters may import domain, and domain never imports adapters.

Contract
--------
- Append-only by API: there is no update or delete method. Explicit Owner
  deletion arrives with m02 and will need its own purge path and a decision.
- Expected failures are returned as ``Err`` carrying a ``TraceStoreError`` with a
  stable ``code`` and a fixed safe message. An error never contains SQL text,
  file paths or event data.
- ``read_trace`` returns the events of one trace ordered by ``seq``. An unknown
  trace id is ``Err(TraceNotFound)``, so replay can say "cannot be reconstructed"
  instead of showing an empty trace. A stored row that no longer validates is
  ``Err`` with code ``trace_corrupt_row``; other traces stay readable.
- ``list_traces`` returns the newest traces first.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol

from mellow.domain.trace.events import TraceEvent
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Result

# Stable machine codes. Messages are fixed strings; never interpolate a value.
STORE_UNAVAILABLE: Final = "trace_store_unavailable"
STORE_CLOSED: Final = "trace_store_closed"
STORE_BUSY: Final = "trace_store_busy"
STORE_FULL: Final = "trace_store_full"
WRITE_FAILED: Final = "trace_write_failed"
READ_FAILED: Final = "trace_read_failed"
DUPLICATE_SEQUENCE: Final = "trace_duplicate_sequence"
NOT_FOUND: Final = "trace_not_found"
CORRUPT_ROW: Final = "trace_corrupt_row"
INVALID_LIMIT: Final = "trace_invalid_limit"
MIGRATION_FAILED: Final = "trace_migration_failed"
SCHEMA_TOO_NEW: Final = "trace_schema_too_new"
BACKUP_FAILED: Final = "trace_backup_failed"


class TraceStoreError(MellowError):
    """A Trace Store operation failed. ``code`` says how; the message is fixed and safe."""

    default_code = WRITE_FAILED


class TraceNotFound(TraceStoreError):
    """No trace with the requested id is stored."""

    default_code = NOT_FOUND


@dataclass(frozen=True, slots=True)
class TraceSummary:
    """One line of the trace list: shape only, never conversation text.

    ``request_summary`` is built from the first ``input.received`` event's
    channel and length (for example ``"chat, 42 chars"``), or ``None`` if the
    trace did not start with one.
    """

    trace_id: TraceId
    started_at: datetime
    event_count: int
    request_summary: str | None


class TraceStore(Protocol):
    """Append-only trace storage."""

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        """Store ``event``, creating its trace on first use. Atomic.

        A second event with the same ``(trace_id, seq)`` is
        ``Err`` with code ``trace_duplicate_sequence`` and changes nothing.
        """
        ...

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        """Return the trace's events ordered by ``seq``, or ``Err(TraceNotFound)``."""
        ...

    def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
        """Return up to ``limit`` (1..1000) summaries, newest first."""
        ...
