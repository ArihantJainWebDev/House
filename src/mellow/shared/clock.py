"""Clock protocol. Domain code takes time from a ``Clock``, never the wall clock."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """Source of the current time."""

    def now_utc(self) -> datetime:
        """Return the current time as a timezone-aware UTC datetime."""
        ...
