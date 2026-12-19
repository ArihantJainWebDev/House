"""Shared pytest configuration: Hypothesis profiles and small fixtures."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.fixtures.hypothesis_profile import load_mellow_profile
from tests.fixtures.m02 import (
    FictionalSecrets,
    SqliteMigrationFixture,
    TemporaryEncryptedStore,
    make_fictional_secrets,
    make_sqlite_migration_fixture,
    make_temporary_encrypted_store,
)

# Keep one shared profile for every property suite. It prints reproduction
# details and runs at least 100 examples without wall-clock deadlines.
load_mellow_profile()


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


@pytest.fixture
def temporary_encrypted_store(tmp_path: Path) -> TemporaryEncryptedStore:
    """Fresh encrypted-store coordinates under pytest's temporary directory."""
    return make_temporary_encrypted_store(tmp_path)


@pytest.fixture
def fictional_secrets() -> FictionalSecrets:
    """Fictional planted values for secret-locality tests."""
    return make_fictional_secrets()


@pytest.fixture
def sqlite_migration_fixture(tmp_path: Path) -> SqliteMigrationFixture:
    """Small versioned SQLite input for migration tests."""
    return make_sqlite_migration_fixture(tmp_path)
