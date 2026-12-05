"""Deterministic, timezone-aware temporal context for one request.

The provider receives all time through the ``Clock`` port.  It keeps only the
last valid observation on that provider instance; no process-global timing
state is used.  A clock that moves backwards is treated as an ordering
anomaly: the new observation becomes the latest baseline, but elapsed time is
reported as ``None`` rather than a negative duration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from mellow.shared.clock import Clock
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class TimeContext:
    """The temporal values made available to the reasoning loop."""

    now_utc: datetime
    local_now: datetime
    timezone_name: str
    elapsed_since_previous: timedelta | None
    is_first_request: bool
    local_date: str
    local_time: str
    time_of_day: str


@dataclass(slots=True)
class TimeContextProvider:
    """Capture temporal context using an injected clock and owner timezone."""

    clock: Clock
    timezone: ZoneInfo
    _previous_utc: datetime | None = field(default=None, init=False, repr=False)

    def capture(self) -> Result[TimeContext, ValidationError]:
        """Capture one observation, reading the injected clock exactly once."""
        observed = self.clock.now_utc()
        if observed.tzinfo is None or observed.utcoffset() is None:
            return Err(ValidationError("clock timestamp must be timezone-aware UTC"))
        if observed.utcoffset() != timedelta(0):
            return Err(ValidationError("clock timestamp must be UTC"))

        now_utc = observed.astimezone(UTC)
        previous = self._previous_utc
        self._previous_utc = now_utc
        elapsed = None if previous is None else now_utc - previous
        if elapsed is not None and elapsed < timedelta(0):
            elapsed = None

        local_now = now_utc.astimezone(self.timezone)
        return Ok(
            TimeContext(
                now_utc=now_utc,
                local_now=local_now,
                timezone_name=self.timezone.key,
                elapsed_since_previous=elapsed,
                is_first_request=previous is None,
                local_date=local_now.strftime("%Y-%m-%d"),
                local_time=local_now.strftime("%H:%M:%S"),
                time_of_day=_time_of_day(local_now.hour),
            )
        )


def _time_of_day(hour: int) -> str:
    """Return a stable descriptive category without response instructions."""
    if hour < 6:
        return "night"
    if hour < 12:
        return "morning"
    if hour < 18:
        return "afternoon"
    if hour < 22:
        return "evening"
    return "night"
