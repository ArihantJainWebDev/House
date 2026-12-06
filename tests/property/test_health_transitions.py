"""Property coverage for safe health transition trace emission."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from hypothesis import given, settings, strategies as st

from mellow.domain.health.monitor import HealthMonitor
from mellow.ports.health import HealthStatus, HealthStatusKind


FIXED_NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
COMPONENT = "provider-generated"


@dataclass(frozen=True)
class FixedClock:
    """Clock injected into the monitor so checks have deterministic timestamps."""

    value: datetime = FIXED_NOW

    def now_utc(self) -> datetime:
        return self.value


class GeneratedHealthCheck:
    """Fake check that replays generated observations one check at a time."""

    name = COMPONENT

    def __init__(self, observations: tuple[HealthStatus, ...]) -> None:
        self._observations = observations
        self._calls = 0

    async def check(self) -> HealthStatus:
        observation = self._observations[min(self._calls, len(self._observations) - 1)]
        self._calls += 1
        return observation


_HEALTH_OBSERVATION = st.one_of(
    st.just("available"),
    st.sampled_from(("unavailable", "unknown")).flatmap(
        lambda kind: st.tuples(st.just(kind), st.sampled_from(("offline", "warming", "degraded")))
    ),
).map(
    lambda value: ("available", "ok") if value == "available" else value
)


@st.composite
def health_sequences(draw: st.DrawFn) -> tuple[tuple[str, str], ...]:
    """Generate bounded sequences containing repeated and changed observations."""

    return tuple(draw(st.lists(_HEALTH_OBSERVATION, min_size=1, max_size=8)))


@given(health_sequences())
@settings(max_examples=100, deadline=None, print_blob=True)
def test_generated_health_transitions_emit_exactly_one_safe_event_per_change(
    observations: tuple[tuple[str, str], ...],
) -> None:
    """**Validates: Requirements 9.3**"""

    statuses = tuple(
        HealthStatus(HealthStatusKind(kind), COMPONENT, reason, FIXED_NOW)
        for kind, reason in observations
    )
    emitted: list[dict[str, str]] = []
    monitor = HealthMonitor(
        provider_checks=[GeneratedHealthCheck(statuses)],
        clock=FixedClock(),
        trace_callback=lambda data: emitted.append(dict(data)),
    )

    async def run_checks() -> None:
        for _ in statuses:
            await monitor.check_all()

    asyncio.run(run_checks())

    expected_changes = [
        (before, after)
        for before, after in zip(observations, observations[1:])
        if before != after
    ]
    assert len(emitted) == len(expected_changes)
    assert len(monitor.transitions()) == len(expected_changes)

    expected_events = [
        {
            "component": COMPONENT,
            "kind": "provider",
            "from_status": before_kind,
            "to_status": after_kind,
            "reason": after_reason,
        }
        for (before_kind, _before_reason), (after_kind, after_reason) in expected_changes
    ]
    assert emitted == expected_events

    for event in emitted:
        assert set(event) == {
            "component",
            "kind",
            "from_status",
            "to_status",
            "reason",
        }
        assert all(isinstance(value, str) for value in event.values())
        assert event["component"] == COMPONENT
        assert event["kind"] == "provider"
        assert event["from_status"] in {status.value for status in HealthStatusKind}
        assert event["to_status"] in {status.value for status in HealthStatusKind}
        assert event["reason"] in {"ok", "offline", "warming", "degraded"}
