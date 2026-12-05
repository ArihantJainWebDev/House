"""System clock adapter: the only wall-clock read in m01."""

from __future__ import annotations

from datetime import UTC, datetime


class SystemClock:
    """``Clock`` implementation backed by the operating system time."""

    def now_utc(self) -> datetime:
        return datetime.now(UTC)
