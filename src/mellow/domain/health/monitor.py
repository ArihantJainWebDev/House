"""Concurrent, bounded health checks for registered providers and tools.

The monitor is deliberately unaware of adapters, bootstrap wiring, and trace
emitter implementations.  Callers provide ``HealthCheck`` objects and an
optional callback receiving the validated shape of a ``health.changed`` event.
``check_all`` is asynchronous because checks are I/O-shaped operations and
must run concurrently; ``snapshot`` and ``transitions`` are synchronous,
copy-safe views of the last completed run.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Protocol

from mellow.ports.health import HealthCheck, HealthStatus, HealthStatusKind
from mellow.shared.clock import Clock
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err


class HealthChangedCallback(Protocol):
    """Callback for the safe data shape of one health transition."""

    def __call__(self, data: Mapping[str, str]) -> object: ...


@dataclass(frozen=True, slots=True)
class HealthTransition:
    """An immutable record of a component's state or reason change."""

    component: str
    kind: str
    from_status: HealthStatusKind
    to_status: HealthStatusKind
    reason: str

    def as_event_data(self) -> Mapping[str, str]:
        """Return exactly the fields accepted by the trace event schema."""
        return MappingProxyType(
            {
                "component": self.component,
                "kind": self.kind,
                "from_status": self.from_status.value,
                "to_status": self.to_status.value,
                "reason": self.reason,
            }
        )


class HealthMonitor:
    """Run all configured health checks without allowing one to stop the run."""

    def __init__(
        self,
        provider_checks: Iterable[HealthCheck] = (),
        tool_checks: Iterable[HealthCheck] = (),
        clock: Clock | None = None,
        trace_callback: HealthChangedCallback | None = None,
    ) -> None:
        if clock is None:
            raise ValidationError("clock is required")
        self._clock = clock
        self._trace_callback = trace_callback
        self._checks: dict[str, tuple[str, HealthCheck]] = {}
        for kind, checks in (("provider", provider_checks), ("tool", tool_checks)):
            for check in checks:
                name = self._check_name(check)
                if name in self._checks:
                    raise ValidationError("health check names must be unique")
                self._checks[name] = (kind, check)
        self._snapshot: Mapping[str, HealthStatus] = MappingProxyType({})
        self._transition_history: tuple[HealthTransition, ...] = ()
        self._callback_error_count = 0

    @staticmethod
    def _check_name(check: HealthCheck) -> str:
        try:
            name = check.name
        except Exception as exc:
            raise ValidationError("health check name is invalid") from exc
        # HealthStatus owns the canonical bounded safe-code validation.
        try:
            HealthStatus.available(name)
        except (TypeError, ValidationError) as exc:
            raise ValidationError("health check name is invalid") from exc
        return name

    @property
    def callback_error_count(self) -> int:
        """Number of callback failures observed since construction."""
        return self._callback_error_count

    def snapshot(self) -> Mapping[str, HealthStatus]:
        """Return the last completed result mapping in a read-only wrapper."""
        return MappingProxyType(dict(self._snapshot))

    def transitions(self) -> tuple[HealthTransition, ...]:
        """Return all transitions emitted since construction as an immutable tuple."""
        return self._transition_history

    async def check_all(self, timeout_seconds: float = 2.0) -> Mapping[str, HealthStatus]:
        """Run every check concurrently and return results sorted by component.

        A timeout and an unexpected check exception become ``unknown``.  Task
        cancellation remains cancellation: child checks are cancelled and
        awaited before the cancellation propagates to the caller.
        """
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValidationError("timeout_seconds must be a positive finite number")

        entries = tuple(sorted(self._checks.items()))
        tasks = [asyncio.create_task(self._run_one(name, kind, check, timeout_seconds)) for name, (kind, check) in entries]
        try:
            results = await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        current = {name: result for (name, _), result in zip(entries, results, strict=True)}
        ordered = MappingProxyType(dict(sorted(current.items())))
        previous = self._snapshot
        self._snapshot = ordered
        for name, result in ordered.items():
            old = previous.get(name)
            if old is None or (old.kind == result.kind and old.reason == result.reason):
                continue
            kind = self._checks[name][0]
            transition = HealthTransition(name, kind, old.kind, result.kind, result.reason)
            self._transition_history = (*self._transition_history, transition)
            self._notify(transition)
        return self.snapshot()

    async def _run_one(
        self, name: str, _kind: str, check: HealthCheck, timeout_seconds: float
    ) -> HealthStatus:
        try:
            value = await asyncio.wait_for(check.check(), timeout=timeout_seconds)
            if not isinstance(value, HealthStatus):
                raise TypeError("invalid health result")
            kind = value.kind
            reason = value.reason
        except asyncio.TimeoutError:
            kind = HealthStatusKind.UNKNOWN
            reason = "timeout"
        except asyncio.CancelledError:
            raise
        except Exception:
            kind = HealthStatusKind.UNKNOWN
            reason = "health_check_failed"
        checked_at = self._now()
        try:
            return HealthStatus(kind, name, reason, checked_at)
        except (TypeError, ValidationError):
            return HealthStatus.unknown(name, "health_check_failed", checked_at)

    def _now(self) -> datetime:
        return self._clock.now_utc()

    def _notify(self, transition: HealthTransition) -> None:
        callback = self._trace_callback
        if callback is None:
            return
        try:
            outcome = callback(transition.as_event_data())
            if isinstance(outcome, Err):
                self._callback_error_count += 1
        except Exception:
            self._callback_error_count += 1


__all__ = ["HealthChangedCallback", "HealthMonitor", "HealthTransition"]
