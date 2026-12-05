"""Focused tests for the CP3 health monitor task."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from mellow.domain.health.monitor import HealthMonitor
from mellow.ports.health import HealthStatus
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err


def async_test(function):
    def wrapper(*args, **kwargs):
        return asyncio.run(function(*args, **kwargs))

    return wrapper


FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@dataclass
class FixedClock:
    value: datetime = FIXED

    def now_utc(self) -> datetime:
        return self.value


class SequenceCheck:
    def __init__(self, name: str, *values: HealthStatus) -> None:
        self.name = name
        self.values = list(values)
        self.calls = 0
        self.invocations = 0

    async def check(self) -> HealthStatus:
        self.calls += 1
        value = self.values[min(self.calls - 1, len(self.values) - 1)]
        return value

    async def invoke(self, *_args: object, **_kwargs: object) -> None:
        self.invocations += 1
        raise AssertionError("HealthMonitor must not invoke tools")


@async_test
async def test_preserves_available_unavailable_and_unknown_results_with_clock() -> None:
    checks = [
        SequenceCheck("provider-a", HealthStatus.available("provider-a")),
        SequenceCheck("tool-b", HealthStatus.unavailable("tool-b", "offline")),
        SequenceCheck("tool-c", HealthStatus.unknown("tool-c", "degraded")),
    ]
    result = await HealthMonitor(provider_checks=[checks[0]], tool_checks=checks[1:], clock=FixedClock()).check_all()

    assert list(result) == ["provider-a", "tool-b", "tool-c"]
    assert result["provider-a"].kind.value == "available"
    assert result["tool-b"].reason == "offline"
    assert result["tool-c"].reason == "degraded"
    assert {status.checked_at for status in result.values()} == {FIXED}


@async_test
async def test_checks_run_concurrently_without_sleeping() -> None:
    ready = asyncio.Event()
    entered = 0

    class BarrierCheck:
        def __init__(self, name: str) -> None:
            self.name = name

        async def check(self) -> HealthStatus:
            nonlocal entered
            entered += 1
            if entered == 2:
                ready.set()
            await ready.wait()
            return HealthStatus.available(self.name)

    result = await HealthMonitor(
        tool_checks=[BarrierCheck("tool-a"), BarrierCheck("tool-b")], clock=FixedClock()
    ).check_all()
    assert list(result) == ["tool-a", "tool-b"]
    assert entered == 2


@async_test
async def test_timeout_does_not_block_other_checks() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class HangingCheck:
        name = "tool-hanging"

        async def check(self) -> HealthStatus:
            started.set()
            await release.wait()
            return HealthStatus.available(self.name)

    fast = SequenceCheck("tool-fast", HealthStatus.available("tool-fast"))
    monitor = HealthMonitor(tool_checks=[HangingCheck(), fast], clock=FixedClock())
    task = asyncio.create_task(monitor.check_all(timeout_seconds=0.01))
    await started.wait()
    result = await task
    assert result["tool-hanging"].reason == "timeout"
    assert result["tool-hanging"].kind.value == "unknown"
    assert result["tool-fast"].kind.value == "available"
    release.set()


@async_test
async def test_unexpected_check_exception_isolated() -> None:
    class Broken:
        name = "provider-broken"

        async def check(self) -> HealthStatus:
            raise RuntimeError("private provider detail")

    good = SequenceCheck("provider-good", HealthStatus.available("provider-good"))
    result = await HealthMonitor(provider_checks=[Broken(), good], clock=FixedClock()).check_all()
    assert result["provider-broken"].reason == "health_check_failed"
    assert result["provider-good"].kind.value == "available"


@async_test
async def test_first_run_is_baseline_and_second_run_emits_safe_transition() -> None:
    check = SequenceCheck(
        "tool-state",
        HealthStatus.available("tool-state"),
        HealthStatus.unavailable("tool-state", "offline"),
    )
    events: list[dict[str, str]] = []
    monitor = HealthMonitor(tool_checks=[check], clock=FixedClock(), trace_callback=lambda data: events.append(dict(data)))

    await monitor.check_all()
    assert events == []
    await monitor.check_all()
    assert events == [
        {
            "component": "tool-state",
            "kind": "tool",
            "from_status": "available",
            "to_status": "unavailable",
            "reason": "offline",
        }
    ]
    assert len(monitor.transitions()) == 1
    assert isinstance(monitor.snapshot(), MappingProxyType)


@async_test
async def test_reason_change_emits_once_and_unchanged_result_emits_none() -> None:
    check = SequenceCheck(
        "provider-state",
        HealthStatus.unknown("provider-state", "warming"),
        HealthStatus.unknown("provider-state", "ready"),
        HealthStatus.unknown("provider-state", "ready"),
    )
    events: list[object] = []
    monitor = HealthMonitor(provider_checks=[check], clock=FixedClock(), trace_callback=events.append)
    await monitor.check_all()
    await monitor.check_all()
    await monitor.check_all()
    assert len(events) == 1
    assert monitor.transitions()[0].reason == "ready"


@async_test
async def test_callback_errors_are_counted_and_do_not_stop_other_transitions() -> None:
    first = SequenceCheck("tool-a", HealthStatus.available("tool-a"), HealthStatus.unavailable("tool-a", "offline"))
    second = SequenceCheck("tool-b", HealthStatus.available("tool-b"), HealthStatus.unavailable("tool-b", "offline"))

    def callback(_data: object) -> object:
        return Err(ValidationError("trace rejected"))

    monitor = HealthMonitor(tool_checks=[first, second], clock=FixedClock(), trace_callback=callback)
    await monitor.check_all()
    await monitor.check_all()
    assert monitor.callback_error_count == 2
    assert len(monitor.transitions()) == 2


@async_test
async def test_duplicate_names_are_rejected_and_snapshot_is_copy_safe() -> None:
    with pytest.raises(ValidationError):
        HealthMonitor(
            provider_checks=[SequenceCheck("same", HealthStatus.available("same"))],
            tool_checks=[SequenceCheck("same", HealthStatus.available("same"))],
            clock=FixedClock(),
        )

    check = SequenceCheck("tool-safe", HealthStatus.available("tool-safe"))
    monitor = HealthMonitor(tool_checks=[check], clock=FixedClock())
    result = await monitor.check_all()
    with pytest.raises(TypeError):
        result["other"] = result["tool-safe"]  # type: ignore[index]
    assert monitor.snapshot()["tool-safe"] == result["tool-safe"]


@async_test
async def test_monitor_cancellation_cancels_child_checks_cleanly() -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class Cancellable:
        name = "tool-cancellable"

        async def check(self) -> HealthStatus:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
            return HealthStatus.available(self.name)

    task = asyncio.create_task(HealthMonitor(tool_checks=[Cancellable()], clock=FixedClock()).check_all())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cancelled.is_set()


@async_test
async def test_health_monitor_never_calls_tool_invoke() -> None:
    check = SequenceCheck("tool-only-health", HealthStatus.available("tool-only-health"))
    await HealthMonitor(tool_checks=[check], clock=FixedClock()).check_all()
    assert check.invocations == 0


@async_test
async def test_raising_callback_cannot_stop_monitor_or_other_checks() -> None:
    class BrokenCallbackCheck:
        name = "provider-broken"

        async def check(self) -> HealthStatus:
            raise RuntimeError("private provider detail")

    healthy = SequenceCheck(
        "tool-healthy",
        HealthStatus.available("tool-healthy"),
        HealthStatus.unavailable("tool-healthy", "offline"),
    )

    def callback(_data: object) -> object:
        raise RuntimeError("trace sink failed")

    monitor = HealthMonitor(
        provider_checks=[BrokenCallbackCheck()],
        tool_checks=[healthy],
        clock=FixedClock(),
        trace_callback=callback,
    )
    first = await monitor.check_all()
    assert first["provider-broken"].kind.value == "unknown"
    assert first["tool-healthy"].kind.value == "available"

    # The monitor remains usable after a check failure and callback failure.
    second = await monitor.check_all()
    assert second["tool-healthy"].kind.value == "unavailable"
    assert healthy.calls == 2
    assert monitor.callback_error_count == 1
