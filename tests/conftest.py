"""Shared pytest configuration: Hypothesis profiles and small fixtures."""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

# print_blob=True prints a ``@reproduce_failure`` blob (the reproduction seed)
# when a property fails. deadline=None because wall-clock deadlines flake on
# loaded machines; the tests are deterministic and bounded by example count.
_COMMON = {
    "max_examples": 100,
    "deadline": None,
    "print_blob": True,
    "derandomize": False,
    "suppress_health_check": (HealthCheck.function_scoped_fixture,),
}
settings.register_profile("mellow", **_COMMON)
settings.register_profile("ci", **_COMMON)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "mellow"))


class FixedClock:
    """Deterministic ``Clock`` that returns a fixed UTC instant."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None or at.utcoffset() != timedelta(0):
            raise ValueError("FixedClock needs a timezone-aware UTC datetime")
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


@pytest.fixture
def store_path(tmp_path: Path) -> Path:
    """Path to a not-yet-created SQLite file inside a per-test temp directory."""
    return tmp_path / "mellow.sqlite3"


@pytest.fixture
def fixed_clock() -> FixedClock:
    """A deterministic UTC clock fixed at 2025-01-01T12:00:00Z."""
    return FixedClock(datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC))
