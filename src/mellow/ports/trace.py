"""M01-compatible trace sink port used by M02 decisions.

The trace value is described structurally here rather than imported from the
higher-level trace domain. This keeps the dependency direction intact while
allowing the existing trace event implementation to satisfy the sink.
"""

from __future__ import annotations

from typing import Protocol


class TraceEvent(Protocol):
    """Opaque structured trace value supplied by the trace domain."""


class TraceSink(Protocol):
    """Receive safe, structured trace events without owning persistence."""

    def emit(self, event: TraceEvent) -> None: ...
