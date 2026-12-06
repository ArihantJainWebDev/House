"""Property coverage for safe isolation of failing health checks."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from hypothesis import given, strategies as st

from mellow.domain.health.monitor import HealthMonitor
from mellow.ports.health import HealthStatus


_FIXED_NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@dataclass
class DeterministicClock:
    """Clock that keeps generated checks independent from wall-clock time."""

    def now_utc(self) -> datetime:
        return _FIXED_NOW


class GeneratedCheck:
    """A fake check that either raises or waits behind an explicit gate."""

    def __init__(self, name: str, behavior: str) -> None:
        self.name = name
        self.behavior = behavior
        self.started = asyncio.Event()
        self._timeout_gate = asyncio.Event()
        self.calls = 0

    async def check(self) -> HealthStatus:
        self.calls += 1
        self.started.set()
        if self.behavior == "raise":
            raise RuntimeError("private generated failure")
        await self._timeout_gate.wait()
        return HealthStatus.available(self.name)


class HealthyCheck:
    """A control check proving unrelated checks keep running."""

    name = "tool-healthy"

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.calls = 0

    async def check(self) -> HealthStatus:
        self.calls += 1
        self.started.set()
        return HealthStatus.available(self.name)


async def _run_generated_checks(behaviors: list[str]) -> None:
    failing = [GeneratedCheck(f"tool-failing-{index}", behavior) for index, behavior in enumerate(behaviors)]
    healthy = HealthyCheck()
    monitor = HealthMonitor(
        tool_checks=[*failing, healthy],
        clock=DeterministicClock(),
    )

    first_run = asyncio.create_task(monitor.check_all(timeout_seconds=0.001))
    await asyncio.gather(*(check.started.wait() for check in [*failing, healthy]))
    result = await first_run

    assert set(result) == {check.name for check in [*failing, healthy]}
    assert result[healthy.name].kind.value == "available"
    assert healthy.calls == 1
    for check in failing:
        assert result[check.name].kind.value == "unknown"
        assert result[check.name].reason in {"timeout", "health_check_failed"}

    # A later request still runs after the failing checks have degraded safely.
    second_result = await monitor.check_all(timeout_seconds=0.001)
    assert second_result[healthy.name].kind.value == "available"
    assert healthy.calls == 2
    assert monitor.snapshot()[healthy.name].kind.value == "available"


@given(st.lists(st.sampled_from(("timeout", "raise")), min_size=1, max_size=6))
def test_health_failures_degrade_without_escaping_or_stopping_service(
    behaviors: list[str],
) -> None:
    """**Validates: Requirements 9.5**"""
    asyncio.run(_run_generated_checks(behaviors))
