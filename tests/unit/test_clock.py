from datetime import UTC, datetime, timedelta

from mellow.adapters.system_clock import SystemClock
from mellow.shared.clock import Clock


class FixedClock:
    def __init__(self, at: datetime) -> None:
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


def _read(clock: Clock) -> datetime:
    return clock.now_utc()


def test_fixed_clock_satisfies_protocol() -> None:
    at = datetime(2024, 5, 6, 7, 8, 9, tzinfo=UTC)
    assert _read(FixedClock(at)) == at


def test_system_clock_is_timezone_aware_utc() -> None:
    now = _read(SystemClock())
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)
