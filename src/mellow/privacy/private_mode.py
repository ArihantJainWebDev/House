"""Session-scoped Private Mode and safe memory trace metadata.

Private Mode is deliberately held outside the Memory Store.  It is request
state, keyed by ``SessionId``, so enabling it for one conversation cannot
change persistence behavior for another conversation.  The trace event carries
only opaque session metadata and a boundary/action code; it never carries
exchange text or derived record content.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from threading import RLock
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from mellow.memory.types import SessionId

if TYPE_CHECKING:
    from mellow.ports.trace import TraceSink


PRIVATE_MODE_EVENT: Final[str] = "memory.private_mode"


class PrivateModeBoundary(StrEnum):
    """Boundary at which Private Mode made a safe decision."""

    TRANSITION = "transition"
    REQUEST = "request"
    EXTRACTION = "extraction"


class PrivateModeAction(StrEnum):
    """Safe action codes emitted to the Trace Stream."""

    ENABLED = "enabled"
    DISABLED = "disabled"
    REQUEST_BLOCKED = "request_blocked"
    EXTRACTION_BLOCKED = "extraction_blocked"


@dataclass(frozen=True, slots=True)
class PrivateModeState:
    """Current Private Mode state for one session."""

    session_id: SessionId
    active: bool


@dataclass(frozen=True, slots=True)
class PrivateModeTraceEvent:
    """Safe Trace Stream event for a Private Mode decision.

    ``data`` is intentionally restricted to opaque identifiers, a boolean, and
    closed action/boundary codes.  It has the same ``kind``/``data`` shape as
    the existing trace events while remaining independent of the trace domain.
    """

    session_id: SessionId
    active: bool
    boundary: PrivateModeBoundary
    action: PrivateModeAction

    @property
    def kind(self) -> str:
        return PRIVATE_MODE_EVENT

    @property
    def event_type(self) -> str:
        """Alias used by TraceSink consumers that name event kinds explicitly."""

        return PRIVATE_MODE_EVENT

    @property
    def data(self) -> MappingProxyType:
        """Return only safe, serialisable mode metadata."""

        return MappingProxyType(
            {
                "session_id": str(self.session_id),
                "active": self.active,
                "boundary": self.boundary.value,
                "action": self.action.value,
            }
        )


class PrivateMode:
    """Thread-safe, session-isolated Private Mode state.

    The controller does not persist state.  A fresh controller therefore starts
    inactive for every session, and callers must inject the same controller for
    the lifetime of the Core Service.
    """

    def __init__(self, trace_sink: TraceSink | None = None) -> None:
        self._active_sessions: set[SessionId] = set()
        self._trace_sink = trace_sink
        self._lock = RLock()

    @property
    def trace_sink(self) -> TraceSink | None:
        return self._trace_sink

    def set_active(self, session_id: SessionId, active: bool) -> PrivateModeState:
        """Set one session's state and trace only an actual transition."""

        self._validate(session_id, active)
        with self._lock:
            was_active = session_id in self._active_sessions
            if active:
                self._active_sessions.add(session_id)
            else:
                self._active_sessions.discard(session_id)
        if was_active != active:
            self._emit(
                PrivateModeTraceEvent(
                    session_id,
                    active,
                    PrivateModeBoundary.TRANSITION,
                    PrivateModeAction.ENABLED if active else PrivateModeAction.DISABLED,
                )
            )
        return PrivateModeState(session_id, active)

    def enable(self, session_id: SessionId) -> PrivateModeState:
        return self.set_active(session_id, True)

    def disable(self, session_id: SessionId) -> PrivateModeState:
        return self.set_active(session_id, False)

    def is_active(self, session_id: SessionId) -> bool:
        if not isinstance(session_id, SessionId):
            raise ValueError("session_id must be a SessionId")
        with self._lock:
            return session_id in self._active_sessions

    def boundary_active(
        self,
        session_id: SessionId,
        boundary: PrivateModeBoundary,
    ) -> bool:
        """Read state and report a blocked boundary when it is active."""

        if not isinstance(boundary, PrivateModeBoundary):
            raise ValueError("boundary must be a PrivateModeBoundary")
        active = self.is_active(session_id)
        if active:
            action = (
                PrivateModeAction.REQUEST_BLOCKED
                if boundary is PrivateModeBoundary.REQUEST
                else PrivateModeAction.EXTRACTION_BLOCKED
            )
            self._emit(PrivateModeTraceEvent(session_id, True, boundary, action))
        return active

    def _emit(self, event: PrivateModeTraceEvent) -> None:
        sink = self._trace_sink
        if sink is None:
            return
        try:
            sink.emit(event)
        except Exception:
            # Trace failures must never turn a privacy decision into a reply or
            # worker failure, and the event contains no content to recover.
            return

    @staticmethod
    def _validate(session_id: SessionId, active: bool) -> None:
        if not isinstance(session_id, SessionId):
            raise ValueError("session_id must be a SessionId")
        if not isinstance(active, bool):
            raise ValueError("active must be a boolean")


PrivateModeController = PrivateMode

__all__ = [
    "PRIVATE_MODE_EVENT",
    "PrivateMode",
    "PrivateModeAction",
    "PrivateModeBoundary",
    "PrivateModeController",
    "PrivateModeState",
    "PrivateModeTraceEvent",
]
